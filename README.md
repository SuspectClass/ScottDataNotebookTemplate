# Reproducible data notebook

<!-- PROJECT OVERVIEW: customize this section when starting another analysis. -->
This project analyzes entirely synthetic voting participation. It keeps 60 invented
roster members in its denominators, compares two elections, and summarizes
participation by precinct, including unknown precincts. It contains no real voter
records and does not model vote choice.

- **Notebook:** [example report](notebooks/example_report.py), tracked as Jupytext Python source.
- **Inputs and definitions:** [synthetic snapshot documentation](examples/data/README.md).
- **Report configuration:** [reports.toml](config/reports.toml), including parameters and expected artifacts.
- **Outputs:** Markdown, DOCX, charts, and tables in `exports/<report>/` (see `output_root` in the report configuration).
<!-- END PROJECT OVERVIEW -->

The instructions below describe how to run and maintain this project. This
repository also serves as a starting point for other analyses: follow
[the adaptation checklist](docs/CLONING.md) when creating a new project. There is
one README to maintain; update its project overview and changed commands in place.

To take or update a single feature (for example the repeatable baseline tool) in an
existing project, see [the feature list](docs/FEATURES.md). It names each feature's
source files, tests and dependencies, and how a project records what it has copied.

## What you can do

Run `poetry run poe` to list every task with a one-line description. The baseline tool
is a task too: `poetry run poe snapshot help` lists its commands.

| I want to... | Run |
| --- | --- |
| Run the example report | `poetry run poe execute` |
| Edit it interactively | `poetry run poe materialize`, then `poetry run poe notebook` |
| Check my work (lint, types, tests, smoke run) | `poetry run poe check` |
| Report tool versions for a bug report or validation record | `poetry run poe versions` |
| Make my first baseline | `poetry run poe snapshot capture`, then `poetry run poe snapshot accept` |
| See whether a change altered any results | `poetry run poe snapshot repeat --open` |
| Compare two earlier baselines | `poetry run poe snapshot compare OLD NEW --open` |
| Clean up old baselines | `poetry run poe snapshot cleanup` (preview), `--apply` to delete |
| Take or update a feature in another project | [the feature list](docs/FEATURES.md) |
| Adapt this template to a new analysis | [the adaptation checklist](docs/CLONING.md) |

`snapshot` is also an installed command, so `poetry run poe snapshot ...` is identical to
`poetry run poe snapshot ...`; this document uses the `poe` form.

## Where data, outputs and snapshots live

A self-contained clone keeps everything inside the repository, with inputs under
`examples/data` and captures in `.snapshots/` (gitignored). For real data we recommend
keeping the repository beside the things it must not contain:

```text
my-analysis/            <- any name
  code/                 <- this repository (clone into it)
  data/                 <- inputs (never in Git)
  snapshots/            <- baseline captures
  exports/              <- report outputs
  plans/                <- working notes
```

Point the config at them with paths relative to the repository root, which may start with
`..`: `input_root = "../data"` on each report, and `directory = "../snapshots"` in the
`[snapshot]` table of `config/reports.toml`. Absolute paths are not accepted, so the config
works on any machine with the same layout. Input names in a capture's manifest are recorded
relative to the nearest directory holding both the repository and its input roots
(`data/...` here).

## Start a new project

Install Python 3 (3.11 or newer; the default `python3` is used), Poetry **2.x**, Git,
and Pandoc first. Then:

```bash
git clone <repository-url> my-analysis
cd my-analysis
./scripts/setup_project.py
```

Enter your project name when prompted. Setup configures the package name and README,
installs the locked environment, enables hooks, and creates the local notebook.
It keeps the generic helper package and working synthetic example ready to use.
Internet access is needed for the initial dependency installation.

```bash
poetry run poe execute   # Generate the sample report
poetry run poe notebook  # Open and adapt the sample
```

Replace the example's inputs and analysis when ready. Describe your question and
input definitions in the project overview above. No package/import/notebook renaming
is required. See [adaptation notes](docs/CLONING.md) for later development guidance.

## Manual environment setup

For an existing configured project or recovery from an interrupted installation:

```bash
poetry config virtualenvs.in-project true --local
poetry env use python3
poetry sync --with notebook,dev
poetry run poe enable-hooks
```

Tested on macOS with Python 3.13 and Pandoc 3.x, and in GitHub Actions on Linux
(`poe check`); Windows and other Python versions are untested. Font, platform
or tool changes can alter PNG or DOCX output, and the default comparator reports
such changes rather than normalizing them away. DOCX page layout has not been
verified visually; open the DOCX in Word before publishing it.

`poetry install --with notebook,dev` also installs the project; `sync` additionally
removes packages outside the selected lockfile groups. Keep `poetry.lock` committed.
Do not run `poetry update` as routine setup. A lockfile pins Python dependencies,
not the Python executable, Pandoc, operating system, or fonts. Install Pandoc using
your platform's documented package installer. An absent Pandoc is a clear export
failure. Dependency installation may need internet; report execution does not.

## Open and edit the notebook

The tracked source is [notebooks/example_report.py](notebooks/example_report.py),
in Jupytext percent format. Outputs live in ignored notebook working copies.

```bash
poetry run poe materialize
poetry run poe notebook
```

Materialization refuses to overwrite an existing working copy. Jupyter opens the
notebook in its containing directory, so its interactive `PROJECT_ROOT = ".."`
default resolves correctly. If your editor starts the kernel at the repository
root, set that working copy's `PROJECT_ROOT` to `"."` before running. Save the
working copy before reading template cells. The automated runner injects absolute
paths and does not depend on this interactive working-directory choice.

Edit either the notebook or the percent source, save, then synchronize:

```bash
poetry run poe sync
```

Do not edit both representations concurrently. Sync consults timestamps; resolve
conflicts explicitly and protect unsaved editor changes. Automatic runs always
materialize directly from the Python source, never from a possibly newer local
notebook. Preserve the `parameters`, `report_internal`, and `markdown-template:`
tags. Inspect [the fixture definitions](examples/data/README.md) before changing
analysis assumptions.

## Execute and export

```bash
poetry run poe execute
poetry run poe execute --input-root examples/data --output-root exports
poetry run poe execute --parameters '{"FOCUS_ELECTION":"2024-11-05"}'
poetry run poe clean-exports          # delete the report output directories
```

A run writes to `<output_root>/<report id>/` (default `exports/synthetic-voting/`), overwriting
that report's earlier files in place. The directory holds the report and Data and Methods
Guide Markdown/DOCX, semantic PNGs and TSV tables, plus `manifest.json`: the effective
parameters, the Git state the run started from, input hashes, package and tool versions,
and a hash of every file written. Inputs are read in place and nothing is copied. The
generated and executed notebooks, kernel spec and exporter scratch live in a temporary
directory that is deleted afterwards.

The manifest's `status` says how far to trust the directory:

- `complete`: it holds exactly the files that run wrote;
- `mixed`: it also holds something else, such as a file you added, or a figure written
  by a notebook cell using `FigureManager(export_dir=...)`. Run `clean-exports` and execute
  again to get a `complete` directory;
- `failed`: the last run failed. The files are from the run before it, and
  `failed-run/executed.ipynb` keeps the executed notebook for diagnosis.

A run prints a warning when the working tree differs from HEAD (listing the changed
files) or has no Git revision; `--no-git` skips Git provenance for a broken Git. The
manifest describes the state the run started from and does not re-check it afterwards.

Fresh kernels use the Poetry interpreter through a temporary kernel specification.
No global kernel installation is required. Automated kernels force the headless
Agg plotting backend and reject external socket connections/DNS while allowing
Jupyter's loopback sockets. This is an accidental-network-use guard, not a sandbox
for untrusted code. A kernel launch requires local loopback permission.

**Working interactively.** The example notebook starts an `InteractiveReport` session in its
setup cell (unless `AUTOMATED_RUN` is true, which `poe execute` and snapshots set) and ends
with `session.export(report, project_root=project_root)`. Run the cells as usual; the last
cell writes the report to `exports/<report>/` and previews the Markdown, images included,
right in the notebook. It refuses when a cell failed, a cell has not run in this session, or
a cell's saved source differs from what ran (it was edited and saved afterwards). These
checks compare against the notebook file on disk, so they only see saved edits: unsaved
text in the browser is invisible to the kernel, and Markdown cells and the cell order are
read from the file. Every export therefore prints when the notebook was last saved, warns
if that is earlier than your last cell run, and records it in the manifest. Save
(Cmd/Ctrl-S) before exporting. Pass `allow_partial=True` to
preview work in progress, which lists what the report still lacks. The manifest it writes is
always `mixed`, because a session is not a fresh run from the top: use `poe execute` for a
complete run. Create the session in the first cells, since cells above it ran before
recording began. Cells are matched by the id JupyterLab reports, or by source text, and
identical source without ids is rejected.

To export a fully executed interactive notebook separately:

```bash
poetry run poe export --notebook notebooks/example_report.ipynb --destination exports/manual-report
```

The destination must be new or empty, preventing stale artifacts from satisfying a
new export. Do not export a partially executed notebook.

All relative CLI paths resolve from the invocation directory, which is the explicit
project root by default. From elsewhere, use the CLI's global root option:

```bash
/path/to/project/.venv/bin/notebook-project --project-root /path/to/project execute
```

Report defaults come from `config/reports.toml`; declared JSON parameter overrides
win over those defaults. The runner then injects reserved execution paths. No
environment variables silently override report parameters. `--input-root`,
`--output-root`, `--report`, `--config`, and `--timeout` have explicit meanings in
`poetry run notebook-project execute --help`. Do not put secrets in parameters;
Papermill persists injected values in executed notebooks.

## Report authoring contract

Place each question heading before its calculations. Keep local selection and
interpretation in the notebook; reusable transforms live in the installed package.
`report_internal` removes an entire cell; `markdown-template:<name>` identifies a
unique Markdown template, whose source is excluded. Render it with
`render_markdown_template(name, globals(), notebook_path=...)` and identify the
rendered output with the same name. Supported placeholders are simple names with
Python format specifiers, such as `{count:,}` or `{rate:.1f}`, and may be followed by attribute
and index lookups: `{person.team.size}`, `{states[0]}`, `{stats[mean]:.1f}` (an index key is
written without quotes). The first name must be one of the supplied values, attributes
starting with an underscore are rejected, and a failed lookup names the template. Literal
braces use `{{` and `}}`. Nothing is called or evaluated: `{x.method()}` and `{1+1}` are
rejected.

Text that sits early in the report but depends on later calculations (a summary at the
top) uses a deferred slot: tag a Markdown cell `deferred-markdown:<name>` where the text
belongs (it may also carry `markdown-template:<name>` and serve as the template), and
after the numbers exist call `deferred_markdown(render_markdown_template(...), name)`.
At export the slot cell is replaced, in place, by that text; the text is stored in the
notebook outputs, so no live variables are needed. A missing value, a duplicate, or a
value with no slot fails the export, and an empty string omits the block. The example
report's summary does this; list the name in `required_templates` to require it.

The versioned `application/vnd.notebook-report.v1+json` output contract identifies
Markdown, tables, and figures. It is saved alongside ordinary notebook display
representations. Only these identified code outputs enter the report. Plain report
Markdown remains visible; code, parameters, template sources, logs, previews, and
QA output are excluded. Named figures require alt text, stable names and titles.
Report configuration enumerates required rendered templates, tables, figures, and
files, so a partial export fails. Markdown and media are the inspectable source
for the Pandoc-generated DOCX. See package docstrings and focused tests for details.

### Companion Data and Methods Guide

Keep detailed field definitions, formulas, joins, table grain and derivations in
Markdown cells beside the relevant analysis. Tag each with
`data-guide:<number>-<name>` and `report_internal`, for example
`data-guide:03-elections`. Section numbers must be unique. The sample renders
these sections after all calculations using `render_tagged_markdown_cells`,
with the same restricted placeholders as report templates, and emits identified
`guide` outputs. They remain visible in the notebook and are excluded from the
main report. Internal tags hide source cells from export, not notebook viewers.

Declare the section identifiers in `guide_sections` in report configuration and
require `<slug>-data-and-methods.md` and `.docx` in `required_artifacts`. The
exporter collects the guide outputs in numeric order and creates both documents
beside the report. Missing, empty, duplicate or undeclared sections fail export.
Projects without a companion guide can omit `guide_sections`. Keep the main
report's definitions and caveats sufficient to interpret its findings; put detailed
table documentation in the guide. Both documents and table files participate in
run manifests and baseline comparison.

Define each published table's columns once with `Table`/`Column`
(`notebook_project.table_metadata`), beside the calculation that builds it: name,
description, derivation and unit per column, plus the table's grain and artifact
path. Pass the table as the last argument to `ReportDisplay.display_table`; a frame
whose columns differ from the contract in name, order or count fails before it is
displayed or exported. Render the same contract into the guide with
`Table.guide_markdown()` in a `data-guide` cell, so field documentation cannot
drift from the exported table. Report-specific cohort and denominator prose stays
in the notebook.

Display helpers: `ReportDisplay.preview_table(...)` is notebook-only unless given
`name=`, which publishes the displayed subset as a numbered table plus a row-count
note (naming `export_name` when rows were cut). `display_table` and `table` also
accept a pandas Styler: its formatted text, `na_rep`, hidden index and caption are
kept, CSS is not (multi-level column headers are joined with " / "; newlines in cells are rejected), and the TSV holds the unformatted data (give the caption to
`display_table`, not the Styler). `FigureManager(alt_text, export_dir=None,
dpi=180)` publishes figures as notebook outputs; with `export_dir` it also
writes `<name>.png` and `figures-unnumbered/<name>.png` at once, never inside
`.snapshots` or any `protected_dirs`. Exported DOCX files keep table rows on one
page, use Word's Title style for the guide's `# ` title, and carry figure alt text
as drawing descriptions without visible image captions.

## Checks and hooks

| Command (`poetry run poe …`) | Purpose |
| --- | --- |
| `check-static` | Ruff F rules and lenient MyPy on package/notebook sources |
| `lint-fix` | Explicit safe Ruff fixes |
| `test` | Unit and export-contract tests, without kernel execution |
| `smoke` | Fresh synthetic kernel run/export and independent fixture totals |
| `check` | Static checks, unit tests, tracked-file hygiene, synthetic smoke |
| `check-full` | `check` plus the accepted local baseline repeat |
| `integration` | Explicit snapshot test; set `NOTEBOOK_INPUT_ROOT` first |

`check` needs no private inputs or local accepted baseline. CI runs it with synthetic
fixtures. `integration` fails clearly when requested without `NOTEBOOK_INPUT_ROOT`;
point that variable at a compatible snapshot, for example this project's
`examples/data` using its absolute path. It is excluded from default pytest.

Enable local hooks per clone:

```bash
poetry run poe enable-hooks
poetry run pre-commit validate-config
poetry run pre-commit run --all-files --hook-stage pre-commit
poetry run pre-commit run --all-files --hook-stage pre-push
```

Commit hooks delegate to `check-static`; push hooks delegate to `check`. CI is
independent of local hook installation. No formatter or strict type policy is
adopted by this project.

## Snapshots and baseline review

All snapshot commands live under one executable:

```bash
poetry run poe snapshot help
poetry run poe snapshot help compare
poetry run poe snapshot capture          # All reports and modes; update latest
poetry run poe snapshot verify           # Verify latest
poetry run poe snapshot accept           # Explicitly accept latest after reviewing it
poetry run poe snapshot repeat --open    # Capture again, compare accepted → latest
```

`latest` and `accepted` are visible links inside `.snapshots/`. `latest` means the
most recent successful capture; `accepted` moves only when you explicitly accept.
`capture [PATH]` and `repeat [PATH]` accept an optional destination and never overwrite
one. Omit PATH for a timestamped destination. Failed captures retain diagnosis files
and do not move either pointer.

```bash
poetry run poe snapshot compare                 # accepted → latest, JSON and HTML
poetry run poe snapshot compare OLD NEW --open  # Two existing snapshots
poetry run poe snapshot capture --report synthetic-voting
poetry run poe snapshot capture --report synthetic-voting --mode default
poetry run poe snapshot cleanup                 # Preview only
poetry run poe snapshot cleanup --apply --keep 5
```

To prune automatically, set `enabled = true` (and optionally `keep_newest = N`,
default 5) under `[snapshot.cleanup]` in `config/reports.toml`. After each successful
`capture` or `repeat` the tool deletes older captures beyond the newest `N`, never
the `accepted` and `latest` targets, the new capture, or a `--baseline` you named,
and its output lists what it removed and why the rest was kept. It is off unless
enabled; `--cleanup`/`--no-cleanup` and `--keep-newest N` override it for one run.

Reports are registered once in `config/reports.toml`. Normal parameter defaults live
in `[reports.parameters]`; optional `[reports.modes.NAME]` tables contain overrides.
The default mode is implicit. Adding a notebook and one report entry automatically
includes it in snapshots; there is no second suite/member list. Interactive notebooks
read the same defaults, with optional literal overrides in their parameter cell.

A report's `inputs` may be exact file names or glob patterns (`novi/**/*.csv`); each entry
must match at least one file, and every matched file is hashed. The `[snapshot]` table also
takes `directory` (where captures live), `timeout` (seconds per cell, default 120) and
`[snapshot.ignore_tsv_columns]`, which names TSV columns to leave out of the comparison for
a given file. The last one is part of the recorded comparison policy, so changing it shows
up as a policy difference. `config/reports.toml` has an example of each.

Comparison always generates JSON and HTML; `--open` opens the HTML. Added content
shows the candidate preview, removed content the baseline preview, and changed
content both sides, with explicit labels and green/red/amber status badges. Text,
PNG and DOCX previews work offline. Provenance differences are reported separately.
Exit codes are 0 for equal outputs/success, 1 for differences, and 2 for errors.

`poetry run poe snapshot help [command]` is the full command reference: per-command
behavior, exit codes, kernel selection and the operation lock. `compare --output PATH`
writes the review elsewhere and `repeat --baseline PATH` compares against another
snapshot. Each `accept` is appended to `.snapshots/acceptance.jsonl`. Comparison
policy lives in `config/reports.toml`:

```toml
[snapshot]
png = "pixels"    # or "bytes"
tsv = "ordered"   # or "unordered" (sort whole rows), "bytes"
```

Packages (DOCX, PPTX, XLSX, any ZIP) compare member by member and ignore only the
`created`/`modified` timestamps in `docProps/core.xml`; such packages appear as
"CLOSE ENOUGH" in the review and are not counted as changes. These checks do not
authenticate evidence against someone able to replace all manifests and content,
or establish analytical correctness. The snapshot core is a copied BaselineRunner
with a registry adapter. Mutation/self-tests live in `tests/` and run as part of
`poetry run poe check`; there is no self-test CLI command.

## Preserve and reproduce a run

See [snapshot reconstruction](docs/CLONING.md#reconstruct-a-preserved-run). Keep code/configuration/lockfiles in
Git, private originals and frozen local snapshots outside Git, and publish suitable
frozen releases only when requested. Optional storage can use Drive and Zenodo;
neither is required for this workflow. A hash is an identifier, not an archive.
Keep the original input files (identified by the hashes in the manifest) and the
source snapshot with the manifest. Synthetic fixtures
are intentionally committed. Private data, executed notebooks, outputs, credentials,
and local baselines remain ignored; inspect tracked files because ignore rules do
not remove already tracked content.


## Start another project from this repository

Follow [docs/CLONING.md](docs/CLONING.md) to run setup, replace the example
analysis, define new input contracts, and verify the result. Customize the project
overview at the top of this README, then update any paths, parameters, commands,
and expected results that changed. Keep the operational sections that still apply.
Do not maintain a second README template that can drift from these instructions.

## Development references

- [AGENTS.md](AGENTS.md): instructions for agents implementing or changing notebooks.
- [Design and contracts](docs/DESIGN.md): lasting design decisions and the release acceptance test.

Template conventions version: **1**. Inspired by
[Collegica's Python for Reproducible Research](https://www.collegica.org/python/reproducible-research/).
