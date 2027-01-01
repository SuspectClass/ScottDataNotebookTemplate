# Reproducible data notebook

This project analyzes entirely synthetic voting participation. It keeps 60 invented
roster members in its denominators, compares two elections, and summarizes
participation by precinct, including unknown precincts. It contains no real voter
records and does not model vote choice.

- **Notebook:** [example report](notebooks/example_report.py), tracked as Jupytext Python source.
- **Inputs and definitions:** [synthetic snapshot documentation](examples/data/README.md).
- **Report configuration:** [reports.toml](config/reports.toml), including parameter differences and expected artifacts.
- **Outputs:** Markdown, DOCX, charts, and tables in `exports/<report>/` (see `output_root` in the report configuration).

Replace this overview with your own question and input definitions when you replace the example.

The instructions below describe how to run and maintain this project.

## First step: a baseline

In a new project, run the reports once and keep the result, before changing anything:

```bash
poetry run poe snapshot capture
poetry run poe snapshot accept
```

It shows that the project runs here, and later changes are compared with it.

## What you can do

Commands here are written as `poetry run poe ...`. To type just `poe ...`, activate the project's
environment in your shell (bash or zsh) with `eval $(poetry env activate)`, and `deactivate` when you
are done. Do this in the checkout or worktree you are working in.

Run `poetry run poe` to list every task with a one-line description. The baseline tool
is a task too: `poetry run poe snapshot help` lists its commands.

| I want to... | Run |
| --- | --- |
| Run every report | `poetry run poe execute` (`--report ID` for one) |
| Edit it interactively | `poetry run poe materialize`, then `poetry run poe notebook` |
| Set up VS Code | `poetry run poe vscode` ([details](#using-vs-code)) |
| Check my work (lint, types, tests, hygiene) | `poetry run poe check` |
| Report tool versions for a bug report or validation record | `poetry run poe versions` |
| Make my first baseline | `poetry run poe snapshot capture`, then `poetry run poe snapshot accept` |
| See whether a change altered any results | `poetry run poe snapshot repeat --open` |
| Compare two earlier baselines | `poetry run poe snapshot compare OLD NEW --open` |
| Clean up old baselines | `poetry run poe snapshot cleanup` (preview), `--apply` to delete |
| Publish a finished run to a folder or Google Drive | `poetry run poe publications push --to <location>` ([details](#publish-and-reproduce-a-run)) |
| Rebuild a report and publish it, checking first | `poetry run poe build-and-publish --to <location>` |
| Check that a publication reproduces, in one command | `poetry run poe reproduce-published --from <location>` |
| Rerun a published run on another computer and check it matches | `poetry run poe publications pull --to ../pulled/run`, then `poetry run poe reproduce ../pulled/run` |
| Update a template feature this project took | [the feature list](docs/FEATURES.md), [what this project vendored](docs/VENDORED_FEATURES.md) |

`snapshot` is also an installed command, so `poetry run snapshot ...` is identical to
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
works on any machine with the same layout. The repository may also sit inside its input folder
(`input_root = ".."`): runs may then write to the report's `output_root` or inside the repository, and
snapshots may be saved inside the repository, but nowhere else in the input folder. Input names in a capture's manifest are recorded
relative to the nearest directory holding both the repository and its input roots
(`data/...` here).

**From a Git worktree.** A worktree is another checkout of the repository in a different
folder, so `../data` beside it would not exist. A location that leaves the repository
(`../data`, `../exports`, `../snapshots`) is therefore measured from the main checkout, which
the tools find through Git; a location inside it (`exports`, `.snapshots`) stays in the worktree.
Set `NOTEBOOK_PROJECT_ROOT` to the main checkout's root to name it yourself. A worktree needs its
own environment: run `poetry sync --with notebook,dev` in it, with no other checkout's environment
activated, before you commit or push from it, because the Git hooks run Poe tasks. Worktrees that
run the same report share one output folder, so pass `--output-root` to give each its own.

Remove a worktree with `poetry run poe worktree-remove NAME` from the main checkout (NAME is a
folder under `.claude/worktrees`, or give a path), not with a bare `git worktree remove`, which
leaves the worktree's Poetry environment behind. It removes that environment with
`poetry env remove --all`, then the worktree. It keeps the branch; add `--delete-branch` once it
is merged. A `.venv` that is a symlink is unlinked first, leaving the environment it points to.
Run it from outside the worktree; a relative path is resolved from the repository root.
It refuses, removing nothing:

- uncommitted changes (`--force` removes them anyway);
- a detached HEAD whose commit is on no local or remote branch (`--force` removes it anyway);
- a locked worktree (run `git worktree unlock PATH` first);
- a worktree with no `pyproject.toml` of its own, because Poetry would then act on the main
  checkout's environment (remove that one by hand);
- a worktree folder that is already gone (run `git worktree prune`; prune skips a locked entry, so that one
  is refused as locked: unlock it, then run the command again).

Git-ignored files in the worktree are deleted without asking, including its `.snapshots/`,
`exports/` and `published/`, so copy out anything you want first.

A worktree deleted some other way leaves its environment in Poetry's virtualenvs folder
(`poetry config virtualenvs.path`), named `<project>-<hash>-py<version>`; delete by hand the
ones no checkout uses.

## Manual environment setup

For an existing configured project or recovery from an interrupted installation:

```bash
poetry env use python3
poetry sync --with notebook,dev
poetry run poe enable-hooks
```

Poetry keeps the environment in its own folder (`poetry env info --path` prints it). To keep it in
the checkout instead, as `.venv`, first run `poetry config virtualenvs.in-project true --local`.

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

### Update the shared library

Shared code comes from [CivicNotebookTools](https://github.com/SuspectClass/CivicNotebookTools). `pyproject.toml`
names its `main` branch, and `poetry.lock` records the exact commit, so installs repeat and the library moves only when
you ask. To take newer library code:

```bash
poetry update --lock civic-notebook-tools
poetry sync --with notebook,dev   # add `storage` if you publish to Google Drive
```

`poetry lock` alone keeps the locked commit. Then run `poetry run poe check`, compare a snapshot from before with one
from after, and commit `pyproject.toml` and `poetry.lock`.

## Open and edit the notebook

The tracked source is [notebooks/example_report.py](notebooks/example_report.py),
in Jupytext percent format. Outputs live in ignored notebook working copies.

```bash
poetry run poe materialize                       # every report's notebook; --report ID for one
poetry run poe notebook
```

Materialization never overwrites an existing working copy: asked for every notebook it keeps the
copies there are, and asked for one with `--report` it stops. Jupyter opens the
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

### Add a second notebook

A report that only changes parameters needs no new notebook: see the second table in
`config/reports.toml`. For a notebook of its own:

1. Copy `notebooks/example_report.py` to `notebooks/<name>.py`.
2. In its `parameters` cell set `REPORT_ID`, `OUTPUT_ROOT` (`exports/<report id>`) and
   `TEMPLATE_NOTEBOOK_PATH` (`notebooks/<name>.ipynb`). Interactive runs use these, so left
   unchanged they read the first notebook and write into its exports; `execute` refuses a notebook
   whose values name another report.
3. Add `[reports.<id>]` to `config/reports.toml`, with its own `slug`.
4. For each location it publishes to, give a location of its own with `report = "<id>"`.
5. Run `poetry run poe materialize`, then `poetry run poe check`. The new report changes what a
   snapshot holds, so capture and accept a new baseline.

`execute`, `materialize`, `sync`, `notebook`, the type check and snapshots cover every
report; `--report <id>` narrows `execute`, `materialize`, `sync` and `notebook` to one.
Publishing never picks a report for you when there are several, and neither a push nor a guide's
link uses a location that holds another report's publication.

### Using VS Code

Each checkout or worktree needs its own setup. In its folder, run:

```bash
poetry sync --with notebook,dev
poetry run poe vscode
```

1. Install the Python, Jupyter, Jupytext Sync, Ruff and Mypy Type Checker extensions (`poe vscode` prints
   their ids).
2. Open the folder in VS Code. From the Command Palette, run **Python: Select Interpreter** and choose the
   interpreter whose path `poe vscode` printed, then run **Developer: Reload Window**.
3. If the `.ipynb` does not exist yet, create it with `poetry run poe materialize`.
4. Open the `.ipynb` and choose the same interpreter as its kernel.

Jupytext Sync keeps the `.py` and `.ipynb` paired files in step when you save either one. Without it, VS Code
does not synchronize them: save the notebook, then run `poetry run poe sync`.

`poe vscode` writes `.vscode/settings.json`, which Git ignores, and keeps any other settings already in it.
It turns off Pylance's error reporting, so the Problems panel shows what Ruff and Mypy report under this
project's configuration. `poetry run poe check-static` runs the checks the commit hook runs.

## Execute and export

```bash
poetry run poe execute
poetry run poe execute --input-root examples/data --output-root exports
poetry run poe execute --parameters '{"FOCUS_ELECTION":"2024-11-05"}'
poetry run poe clean-exports --report synthetic-voting   # delete that report's output directory
```

A run writes to `<output_root>/<report id>/` (default `exports/synthetic-voting/`). The report
runs in a temporary directory, the same code a snapshot capture uses, and only when it has
succeeded are its files copied over that report's earlier ones, with `manifest.json` copied in
last. The directory holds the report and Data and Methods Guide Markdown/DOCX, semantic PNGs and
TSV tables, plus the manifest: the effective parameters, the report's registry entry, the Git
state the run started from, input hashes, the lockfile hash and whether the installed packages
matched it, the Python, platform and Pandoc versions, and a hash of every file written. Inputs
are read in place and nothing is copied. The generated and executed notebooks and the kernel spec
live in the temporary directory, which is deleted afterwards. The notebook writes its own report:
its last cell calls `session.write(report, OUTPUT_ROOT)`, which builds the report from what the
cells displayed in that run (and refuses if a cell failed or did not run), and the runner then
checks the files exist, seals them with the manifest and publishes them. A notebook that ends
without writing its report fails the run.

The manifest's `status` says how far to trust the directory:

- `complete`: it holds exactly the files that run wrote;
- `mixed`: it also holds something else, such as a file you added, or a figure written
  by a notebook cell using `FigureManager(export_dir=...)`. Run `clean-exports --report <id>` and execute
  again to get a `complete` directory;
- `failed`: the last run failed. Any files are from the run before it, and
  `failed-run/executed.ipynb` keeps the executed notebook for diagnosis. A run interrupted while
  copying its files in also leaves `failed`, and the files may then be part old, part new.

Files the operating system adds, `.DS_Store` and the `._*` files macOS writes on FAT drives, are
never part of a run: they are not sealed, compared, published or matched by input patterns. A run
names any it left out.

The manifest holds no absolute paths, so it describes the run, not the machine. With a clean
tree, another person can rerun it: check out `git.commit`, `poetry sync` (the lockfile hash is
`lock_sha256`), restore inputs that match the hashes in `inputs`, use the recorded Python and
Pandoc, and run `poe execute` with the recorded `parameters`. The platform is recorded because
fonts and rendering can change PNG and DOCX output between systems, and DOCX files embed
timestamps, so compare the Markdown, tables and PNGs.

To keep reports built from unredacted data from being shared by mistake, put a file named
`.unredacted` (its content is a note to people) in the directory that holds that data. The
manifest's `unredacted_inputs` lists the inputs that sit in or below a directory with the
marker, in any directory above them and following symlinks. Publishing a run
(`poe publications push`) refuses one whose list is not empty. A directory with no
marker is not checked, so the marker has to be placed on purpose.

A run prints a warning when the working tree differs from HEAD (listing the changed
files) or has no Git revision; `--no-git` skips Git provenance for a broken Git. The
manifest describes the state the run started from and does not re-check it afterwards.

A run refuses to start when the installed package versions differ from `poetry.lock` (run
`poetry sync`); `--no-lock-check` skips the check for a deliberate experiment and the manifest
records `environment_matches_lock` as null. The check compares versions only. It ignores the
project's own package, `pip`, `setuptools`, `wheel` and any names in
`[tool.notebook-project] unlocked_packages` in `pyproject.toml`.

Automated runs use the Poetry interpreter with a headless plotting backend and block outside
network connections, so a report that fetches data fails by design.

**Working interactively.** The example notebook starts an `InteractiveReport` session in its
setup cell and ends with `session.export(report, project_root=project_root)` (a run by `poe execute` or a
snapshot, where `AUTOMATED_RUN` is true, calls `session.write` there instead). Run the cells as usual; the last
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
complete run. To change the files the report is written as, subclass `InteractiveReport` and override
`export_documents`. Create the session in the first cells, since cells above it ran before
recording began. Cells are matched by the id JupyterLab reports, or by source text, and
identical source without ids is rejected.

All relative CLI paths resolve from the invocation directory, which is the explicit
project root by default. From elsewhere, use the CLI's global root option:

```bash
"$(poetry -C /path/to/project env info --path)/bin/python" -m notebook_project.commands execute --project-root /path/to/project
```

Parameter defaults are the literals in the notebook's `parameters` cell. A report in
`config/reports.toml` lists only what it changes (`[reports.<id>.parameters]`), and JSON overrides
given to `--parameters` win over both; a name the notebook does not have is an error at either level. The runner then injects reserved
execution paths. No
environment variables silently override report parameters. `--input-root`,
`--output-root`, `--report`, `--config`, `--parameters`, `--no-git`, `--no-lock-check` and `--timeout` have explicit meanings in
`poetry run poe execute --help`. Do not put secrets in parameters;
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
QA output are excluded. Named figures require alt text (given to `figman.render(..., alt_text=)` beside the plot),
stable names and titles. Report configuration names the required rendered templates; figures and tables are
not listed anywhere, since each is written where the notebook renders it and the manifest records every file
written (a snapshot comparison shows an output that appeared, disappeared or changed). Markdown and media are the inspectable source
for the Pandoc-generated DOCX. See package docstrings and focused tests for details.

### Companion Data and Methods Guide

Keep detailed field definitions, formulas, joins, table grain and derivations in
Markdown cells beside the relevant analysis. Tag each with
`data-guide:<name>` and `report_internal`, for example
`data-guide:elections`. The guide reads in notebook order, so a section sits beside the
analysis it documents; names only need to be unique. To place a section elsewhere (the
data sources first, say), add a Markdown cell tagged `guide-slot:<name>` where it should
appear: the section of that name is used there instead of where its own cell is. A slot
with no section, or a duplicate slot, fails the export. The sample does this for its
input tables: that section sits beside the validation code and a slot places it second. The sample renders
these sections after all calculations using `render_tagged_markdown_cells`,
with the same restricted placeholders as report templates, and emits identified
`guide` outputs. They remain visible in the notebook and are excluded from the
main report. Internal tags hide source cells from export, not notebook viewers.

Declare the section identifiers in `guide_sections` in report configuration and
the exporter writes `<slug>-data-and-methods.md` and `.docx`. The
exporter collects the guide outputs in notebook order and creates both documents
beside the report. Missing, empty, duplicate or undeclared sections fail export.
Projects without a companion guide can omit `guide_sections`. Keep the main
report's definitions and caveats sufficient to interpret its findings; put detailed
table documentation in the guide. Both documents and table files participate in
run manifests and baseline comparison.

Define each published table's columns once with `Table`/`Column`
(`civic_notebook_tools.authoring.table_metadata`), beside the calculation that builds it: name,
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
`display_table`, not the Styler). `FigureManager(export_dir=None,
dpi=180, software="notebook-report")` publishes figures as notebook outputs (`software` is the PNG
files' `Software` text; `None` keeps matplotlib's own); with `export_dir` it also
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
| `check` | Static checks, unit tests, tracked-file hygiene; it does not run your reports (compare a snapshot for that) |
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
poetry run poe snapshot capture          # All reports; update latest
poetry run poe snapshot verify           # Verify latest
poetry run poe snapshot accept           # Explicitly accept latest after reviewing it
poetry run poe snapshot repeat --open    # Capture again, compare accepted → latest
```

`latest` and `accepted` are visible links inside `.snapshots/`. `latest` means the
most recent successful capture; `accepted` moves only when you explicitly accept.
With `--report <id>`, `repeat` and `compare` cover that report alone, also against a baseline of
every report.

`capture [PATH]` and `repeat [PATH]` accept an optional destination and never overwrite
one. Omit PATH for a timestamped destination. Failed captures retain diagnosis files
and do not move either pointer.

```bash
poetry run poe snapshot compare                 # accepted → latest, JSON and HTML
poetry run poe snapshot compare OLD NEW --open  # Two existing snapshots
poetry run poe snapshot capture --report synthetic-voting
poetry run poe snapshot cleanup                 # Preview only
poetry run poe snapshot cleanup --apply --keep 5
```

To prune automatically, set `enabled = true` (and optionally `keep_newest = N`,
default 5) under `[snapshot.cleanup]` in `config/reports.toml`. After each successful
`capture` or `repeat` the tool deletes older captures beyond the newest `N`, never
the `accepted` and `latest` targets, the new capture, or a `--baseline` you named,
and its output lists what it removed and why the rest was kept. It is off unless
enabled; `--cleanup`/`--no-cleanup` and `--keep-newest N` override it for one run.
"Newest" is by the modification time of each capture's `manifest.json`. Cleanup never reads
a manifest, so an old or damaged capture cannot stop it; a directory without a `manifest.json`
is not a capture, so it is listed under `without_manifest` and never deleted.

Reports are registered once in `config/reports.toml`. Parameter defaults live in the
notebook's `parameters` cell, which may hold only literals; adding a parameter means
editing only the notebook. A report entry may add `[reports.<id>.parameters]` for the values
that differ from those defaults, so two reports can share one notebook: a variant of a
report is another report with its own id, slug and artifact names (the example's
`synthetic-voting-earlier` sets `FOCUS_ELECTION`).
Adding a notebook and one report entry automatically includes it in snapshots; there is
no second suite/member list. An interactive session uses the values in the cell, so edit
them there to try a report's overrides. A snapshot keeps the registry but no code, so
`snapshot verify` checks the parameters the registry sets; the run manifest and the executed
notebook record the full parameters each run used.

A notebook reads its input files through `InputFiles(input_root, OUTPUT_ROOT)`
(`inputs.file("voters.csv")`, `inputs.files("novi/**/*.csv")`): names or glob patterns, each of
which must match at least one file or the notebook fails, naming what is missing and what the
directory holds. Each file read this way is hashed into the run's manifest as the notebook reads
it; a file read any other way is not recorded, and a run that records no inputs fails. In an
interactive session pass no output root and nothing is written. The `[snapshot]` table also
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

## Publish and reproduce a run

Publishing is optional and only on request. `poe publications push` copies a finished run's
exports (`exports/<report id>/`, sealed by its `manifest.json`) to a **location**: a folder, or
a Google Drive folder. It refuses a run whose manifest is not `complete`, was made from an unclean
Git tree or a drifted environment, or read inputs under a directory marked `.unredacted`.

```bash
poetry run poe execute                                  # make the run
poetry run poe publications --report synthetic-voting push   # to the location that declares the report
poetry run poe publications push --to releases          # a named location
poetry run poe publications list --at official          # its publications, newest first
poetry run poe publications verify --at official        # check it against its publication.json
poetry run poe publications unlock --at official        # Google Drive: allow edits by hand; `lock` again
poetry run poe publications rollback v1 --at official   # restore an earlier version as a new one
poetry run poe publications pull --from official --to ../pulled/run
poetry run poe publications snapshots --at releases     # a "new" location's folders
```

Locations are named under `[locations.<name>]` in `config/reports.toml` (`url`, and `mode`:
`update` publishes in place and keeps the host's version history, `new` makes a
`<report id>-<time>` folder per push). `url` is a folder (relative folders are measured like
`input_root`) or `gdrive:<folder id>`. A name given to `--to`, `--from` or `--at` that no
`[locations]` entry defines is an error that lists the defined names; give a folder as a path
(`./name`, `../name`, `/name`). `config/reports.local.toml` is not tracked and overrides
the tracked file key by key, so folder ids and personal paths stay out of Git.
There is no default location: a command publishes, pulls or locks only where you say, with `--to`, `--from` or `--at`,
or with `--report` when exactly one location declares that report. A `default` or `data_default` under `[storage]` is
refused.
`publication.json` is written last and records each file's id, version and sha256; `pull` checks
every file against it before keeping any.

Every file a push writes to a Google Drive location is locked against edits (Drive's lock icon), so
opening a published file in Google Docs and typing in it cannot change it; a push or a rollback
unlocks it as needed. If Drive refuses to lock a file, the push stops and says so; to publish to
such a location without locks, give it `lock = false` next to its `url`. A publication made before
this can be locked with `publications lock`.

A published file that did change makes the `curl` line stop with a hash mismatch. Run
`publications verify` before you share a link; it names every file that differs or is unlocked. To
put the files back, take the newest publication's version from `publications list` and run
`publications rollback <version>`. Download published files to read them; do not open them in Drive.

### A folder that already has links out

Someone may already hold a link to a file in the folder you publish to, and file names can change between versions of
a report. Two settings on a location, best kept in `config/reports.local.toml` because they describe one folder's
history, deal with that:

```toml
[locations.official]
ignore = ["flyer.pdf"]                           # in the folder, not ours: never reported as left over
copies = { "old-name.docx" = "new-name.docx" }   # extra name = published file it copies
```

A push writes each published file under its own name, and again under each extra name in `copies`, as an update of
the same Drive file, so a link to the old name shows the current version. Copies are locked like other published
files, and `lock` and `unlock` include them. Otherwise a copy is only a convenience: it is not in
`publication.json`, `verify` does not compare its content, `rollback` does not restore it (it keeps what was last
pushed until the next push), and a pulled run does not contain it. A name in `copies` may not be a published file, and
the file it copies must be in the run, or the push is refused before anything is written. To keep a link to a file
whose name changed, rename the file in Drive (its id and link stay) so the push finds it by the new name.

### One location per report

A location holds one report's publication. With several reports, give each its own locations and
say which report each holds. A location updated in place (`mode = "update"`) must declare `report`, or
it is refused; a `new` location and a data location need none:

```toml
[reports.synthetic-voting]
guide_location = "official"      # what this report's guide tells readers to reproduce

[locations.official]
url = "published/official"
report = "synthetic-voting"
```

(`[reports.synthetic-voting]` here stands for the report's existing table.) A command that names a
location then needs no `--report`, and one that names only `--report` uses the location that declares it; if several
do, name the location. A `--report` that disagrees with the location is refused, as is a push over a publication of
another report.

#### Rename a report or move its publication

To **move** a publication, change the location's `url` (or add a location and point `guide_location`
at it), run the report and push. The old publication stays where it was, and reproduce lines already
handed out still point at it. A new Google Drive location needs `publications reserve` before the run.

To **rename** a report, change its table name `[reports.<id>]` and the `report =` of its locations,
commit, run it, and push once with the earlier id:

```bash
poetry run poe publications --report new-id push --replaces old-id   # add --to if several locations hold it
```

The publication keeps its address, so reproduce lines already handed out now reproduce the renamed
report; `publications rollback` restores the earlier one. Also:

- A `new` location lists only snapshots named for the current id. Pull an earlier one by giving its
  folder to `--from`.
- A reservation is recorded under the report id: run `publications reserve` again.
- `exports/old-id/` is left behind; delete it by hand.
- Snapshot comparisons show the old id removed and the new one added: check, then accept a new capture.

### The input data

`poe data push` publishes the input files the run read (the files its manifest names, each checked
against the hash the run recorded) to the location you name with `--to`, or else to the one named by
`data = "<name>"` on the report's location, so with several reports give `--report <id>` or `--to`. A publication then records
where its data is. `poe data pull --for-publication
../pulled/run` fetches the version of the data that a pulled run was made from. Data under a
`.unredacted` directory is never published.

### Where each input came from, and inputs that are linked

A report can keep a table saying where each of its input files came from. Name it, as a path under
the report's `input_root`, in the report's table in `config/reports.toml`:

```toml
[reports.synthetic-voting]
input_sources = "input_sources.csv"   # added to the report's existing table
```

The file is a CSV you maintain by hand, one row per input:

| Column | |
| --- | --- |
| `source_file` (required) | the path under the input root, as the manifest names it |
| `capture_basis` (required) | how you know where it came from, even `made by hand` |
| `sha256` (required) | the file's hash |
| `type` | blank or `stored`: published with your data. `link`: fetched again from `download_url` |
| `title`, `publisher`, `description`, `release` | what it is, for readers |
| `download_url`, `landing_url` | where it is downloaded from, and the page that links to it |
| `captured_utc` | when you got it, ISO 8601 with an offset |
| `processing`, `license`, `notes` | what you changed, the terms, and notes for yourself |

A run then refuses an input that has no row or whose bytes do not match its row, lists the table
among the inputs, and records each row in `manifest.json` as `input_sources`. A notebook can put the
list in its guide with `inputs.sources_markdown("input_sources.csv")`.

Use `link` for a file that is too large, or that you may not redistribute. Its `download_url` must be
an `https` link. `poe data push` records the link and does not upload the file; `poe data pull`,
`poe reproduce` and the one-line command download it and keep it only if the hash matches. A run made
before the report named the table is refused by `data push`; run the report again first.

The one-line command downloads linked inputs only with a script that knows about links. The line a
push prints uses the current commit, so it does. A tag made earlier, such as `reproduce-v1`, does
not: cut a new tag and set `GUIDE_REPRODUCE_REF` to it before publishing a guide for a report with
linked inputs.

### Reproduce a run

```bash
poetry run poe publications pull --from official --to ../pulled/run   # the published run
poetry run poe checkout-run ../pulled/run     # the commit and lockfile its manifest names
poetry run poe reproduce ../pulled/run        # rerun with its settings, then compare
poetry run poe compare-exports ../pulled/run  # compare it with the report's own exports
```

`reproduce` first checks that this checkout is what the manifest says made the run (commit, clean
tree, lockfile, environment, and the input files the manifest names), because a rerun from anything
else proves nothing. It cannot see an input file the run did not read. It reruns into a new
temporary folder and ends with `Result: identical` or the differences (DOCX and PPTX
files differing only in embedded timestamps count as equivalent). An identical rerun is deleted
unless you give `--keep`; otherwise its path is printed.

If the publication names where its data is, `reproduce` downloads that data into a temporary folder
and reruns on it, which shows that the publication stands on its own. `--input-root <folder>` reads
a folder of yours instead. If the download fails (no Google packages or sign-in, say) and the
report's data folder holds exactly the run's inputs, that folder is used and a note says so.

#### Publish and check in one command

```bash
poetry run poe build-and-publish --to official
poetry run poe reproduce-published --from official
```

`build-and-publish` checks the location, the Git tree, the installed packages and the Google sign-in
before it runs the report into `exports/<report id>/`. It deletes nothing first, so a file there that the
run did not write makes the run `mixed` and stops it before publishing (`poe clean-exports --report <id>` removes that
report's folder). Every later check is on unless you turn it off:

| Step | What it does | Turn off with |
| --- | --- | --- |
| Compare | Shows how the run differs from what is published (a review is saved in `exports/reviews/`), and asks before publishing different files, or identical files made from something else. Nothing changed: nothing is pushed. | `--no-compare-published` |
| Data | Publishes the input data to the location's `data` location, asking first. | `--no-push-data` (checks that the published data holds the run's inputs, and asks if not) |
| Push and verify | Publishes, refusing files in the exports folder that the run did not record. | `--allow-extra-files` (allows them; they are not sent) |
| Reproduce | Runs `reproduce-published`. | `--no-check-reproduce` |

`--yes` runs the same checks, asks nothing and publishes even if nothing changed; use it where there is
no terminal to answer from. `--output-root DIR` builds into
`DIR/<report id>/` and publishes from there, leaving `exports/` alone. `--skip-build` publishes what is already built, and
`--dry-run` only checks and lists the steps.

To publish several reports, use `--all` (every report with a `guide_location`, leaving out any named
with `--skip-report`) or repeat `--report`. Each goes to its `guide_location`, one at a time; if one
fails or is declined the rest are not started, and the command that finishes the job is printed. Give
reports separate `data` locations: a data push replaces the location's list of files.

`reproduce-published` pulls the publication, downloads its data and reruns from your checkout, without
moving it; from another commit it says so and compares anyway. Everything it made is deleted after an
identical result unless `--keep` is given (`--dir` chooses where).

#### Where temporary files go

Reruns, pulled publications and downloaded data go in temporary folders made with Python's
[`tempfile`](https://docs.python.org/3/library/tempfile.html#tempfile.mkdtemp), so `TMPDIR` moves
them, for example to a larger disk. A `TMPDIR` that cannot be used stops the command.

#### From nothing, with one command

Publish the input data first (`poe data push --to <data location>`, with `--yes` when there is no
terminal), and name that location with `data = "<name>"` on the one the report is published to. The
publication then records where its data is; without that the line stops, because it has nothing to
fetch the inputs from.

A push prints a line that reproduces what it published, for a folder on Google Drive or on a
computer:

```bash
curl -fsSL 'https://raw.githubusercontent.com/<owner>/<repository>/<ref>/scripts/bootstrap.sh' | sh -s -- <ref> '<publication>'
```

`<ref>` is the commit the line was printed from and `<publication>` the Drive id of
`publication.json`, or its `file:///…/publication.json` URL. The script downloads the publication
(each file checked against `publication.json`), clones the repository at the manifest's commit,
installs from its lockfile, downloads the input files the manifest names (each checked against its
hash) into the report's `input_root`, and runs `poe reproduce`. Everything goes in one new folder,
`./reproduce-<run id>`; `--into FOLDER --no-run` chooses the folder and stops after setup. The push
then warns, without failing, about what would stop the line working for someone else: the commit is
not pushed, the script cannot be fetched (the repository must be public), the run's input data is not
published, or a Drive file is not readable without signing in (share the folders with "anyone with the
link", or set `GOOGLE_ACCESS_TOKEN` from `poe gdrive-token`).

**This names the repository the script is fetched from.** Setup sets it to the clone's GitHub
`origin` (or `--repository OWNER/NAME`) in `scripts/bootstrap.sh`, `scripts/bootstrap.py` and
`src/notebook_project/publishing.py`. If there was no GitHub origin then, or the repository moves,
change it in those three files by hand. Once the repository is pushed, create the tag the guide uses
(`git tag reproduce-v1 && git push origin reproduce-v1`).

#### Prerequisites

To reproduce a report you need Python 3.9 or newer (only for the setup script), Git, Poetry 2.x and
Pandoc, as for [setup](docs/CLONING.md).

#### The guide's reproducibility check

The Data and Methods Guide can tell readers how to reproduce the report. Name the location whose
publication the report's guide points at, in its table in `config/reports.toml`:

```toml
[reports.synthetic-voting]
guide_location = "official"   # added to the report's existing table
```

There is no project-wide default: a report with no `guide_location` gets no Reproducibility section, and a
`[storage] guide_location` is refused, so no guide can name another report's publication. To point a report elsewhere on
one computer, repeat its table with only `guide_location` in `config/reports.local.toml`; nothing
else of a report can be changed there. A location that declares `report` can only be the guide
location of that report.

The runner looks up that publication's address before the run starts and gives it to the notebook
as the parameter `REPRODUCE_PUBLICATION`, which the manifest records so a rerun reuses it. The
example notebook turns it into a "Reproducibility check" section (wording to adapt). Without
`guide_location` the section is empty. A `new` location has no address until it is published, so
`poe publications reserve --to <location>` creates one first (set `reservations_file` under
`[storage]` to say where reservations are recorded); the next push into that location fills it in.

### Google Drive

```bash
poetry install --with storage     # the Google libraries (optional)
poetry run poe gdrive-login --write
```

Each person supplies their own OAuth "Desktop app" client, downloaded as JSON, at
`~/.config/notebook-project/google_client.json` (`NOTEBOOK_PROJECT_CONFIG_DIR` changes the folder);
the sign-in is kept beside it, never in the repository. To make a client (Google renames these
pages from time to time, and there is no API for the last steps):

1. In [Google Cloud Console](https://console.cloud.google.com/), create or choose a project.
2. Enable the **Google Drive API** for it (APIs & Services, Library).
3. Set up the **OAuth consent screen** (External, or Internal on a Workspace account) and add
   yourself as a test user. While the app is in Testing, Google warns that it is unverified and
   the sign-in expires after 7 days; run `gdrive-login` again.
4. Credentials, Create credentials, **OAuth client ID**, application type **Desktop app**; download
   the JSON and save it at the path above. One client can serve all your projects.
5. `poetry run poe gdrive-login --write` opens a browser to approve access.

The commands print these steps when the client or the libraries are missing. Drive keeps history for a file written in
place, so a location with `mode = "update"` keeps stable ids.

#### A folder that is not shared publicly

The one-line script reads a Drive folder shared with "anyone with the link". For a folder that is
not, `poetry run poe gdrive-token` prints a short-lived access token for an account that can read it;
put it in `GOOGLE_ACCESS_TOKEN` before running the line.

### Keeping what a run needs

See [snapshot reconstruction](docs/CLONING.md#reconstruct-a-preserved-run). Keep code/configuration/lockfiles in
Git, private originals and frozen local snapshots outside Git, and publish suitable
frozen releases only when requested. Zenodo releases are not built in. A hash is an identifier, not an archive.
Keep the original input files (identified by the hashes in the manifest) and the
source snapshot with the manifest. Synthetic fixtures
are intentionally committed. Private data, executed notebooks, outputs, credentials,
and local baselines remain ignored; inspect tracked files because ignore rules do
not remove already tracked content.

## References

- [AGENTS.md](AGENTS.md): instructions for agents implementing or changing notebooks in this project.
- [Design and contracts](docs/DESIGN.md): the lasting design decisions and contracts this project inherits from the template.
- [Template features](docs/FEATURES.md) and [what this project copied](docs/VENDORED_FEATURES.md): how to take or update a feature.
- [Adaptation notes](docs/CLONING.md): replacing the example and reconstructing a preserved run.
