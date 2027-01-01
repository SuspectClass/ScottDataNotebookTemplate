# Features and where to find them

This template is a collection of features that other projects can take à la carte,
or update later to the template's latest version. This file lists each feature, the
files that make it up, what it depends on, and how to adopt or update it.

Each section answers: *what do I copy, what do I edit, and how do I know it works?*

A project that takes features records them in its own `docs/VENDORED_FEATURES.md`
(see [Tracking what a project has vendored](#tracking-what-a-project-has-vendored)), so
"update the baselines feature" is a one-line request.

## Updating a feature in another project

Features are copied, not installed, and no project depends on this repository at runtime
([DESIGN.md](DESIGN.md)). The exception on this experimental branch: the `registry`, `manifest`,
`display`, `figures`, `templates`, `exporter`, `table-metadata` and `snapshots` features, and the storage and Google
Drive parts of `publish`, come from the CivicNotebookTools library, and features that depend on them need it
installed ([MIGRATING.md](MIGRATING.md) says how to switch).

1. Add the template as a remote and fetch it:
   ```bash
   git remote add template <template-repository-url>   # once
   git fetch template
   ```
2. See what changed since your last copy. Use the file list from the feature's
   section below:
   ```bash
   git log --oneline template/main -- <files from the section>
   git diff HEAD template/main -- <files from the section>
   ```
3. Copy the files marked **copy as is** over your versions. Merge the files marked
   **project-owned** by hand: the diff shows what changed in the template, and your
   project's own settings stay.
4. Add the **tests**, **config**, **dependencies** and **ignore rules** the section
   lists.
5. Run `poetry run poe check`. Then follow the feature's own verification step.
6. Update the feature's row in your `docs/VENDORED_FEATURES.md` with the template
   commit you copied from and today's date, so the next update knows its starting
   point.

Rules for copied files:

- Commit the verbatim copy by itself. In the next commit, add a header to each copied
  file (a docstring or comment at the top) saying it was copied unchanged apart from
  that header, with the date and a GitHub link to the file at the template commit you
  copied (`<repository URL>/blob/<commit>/<path>`). The author sees it when opening
  the file, and it shows up as one known block in each later diff against the template.
- A **copy as is** file is kept recognizable: prefer configuration, a subclass or the
  project-owned file to editing it. If you edit it for your project, add the change
  under "Local changes" in `docs/VENDORED_FEATURES.md`; if the change is general,
  contribute it back to the template (a should, not a must).
- If a feature depends on another feature, bring that one too. Dependencies are
  listed per feature, and the module graph is at the end.

## Feature list

The **ID** is the name used in `docs/VENDORED_FEATURES.md`. A request such as "update
the baselines feature" means the feature with that ID (or name).

| ID | Feature | Use it for | Section |
| --- | --- | --- | --- |
| `registry` | Report registry | One place to declare reports, parameters, artifacts | [1](#1-report-registry) |
| `runner` | Notebook runner | Run a notebook in a fresh kernel and export it | [2](#2-notebook-runner) |
| `kernel` | Local kernel with network guard | Offline report execution | [3](#3-local-kernel-with-network-guard) |
| `display` | Report display contract | Mark which notebook outputs belong in the report | [4](#4-report-display-contract) |
| `figures` | Figure manager | Named, described, portable figures | [5](#5-figure-manager) |
| `templates` | Markdown templates and data guide | Prose that uses computed values; companion guide | [6](#6-markdown-templates-and-data-guide) |
| `exporter` | Report exporter | Markdown, DOCX, images and tables from a notebook's run | [7](#7-report-exporter) |
| `baselines` | **Repeatable baselines (`snapshot`)** | Capture, compare, review and accept report outputs | [8](#8-repeatable-baselines-snapshot) |
| `notebook-sync` | Notebook source sync | Jupytext percent source plus working notebooks | [9](#9-notebook-source-sync) |
| `checks` | Checks, hooks and CI | Static checks, tests, hygiene | [10](#10-checks-hooks-and-ci) |
| `setup` | Project setup | One-command setup of a cloned project | [11](#11-project-setup) |
| `agent-instructions` | Agent instructions | Reproducibility conventions for coding agents | [12](#12-agent-instructions-and-design-docs) |
| `table-metadata` | Table metadata | Declare a published table's columns once; validate and document them | [13](#13-table-metadata) |
| `project-readme` | Project README | How to run and maintain a project from the template | [14](#14-project-readme) |
| `manifest` | Run manifest and output status | Record what produced an output folder and whether it is one run's output | [15](#15-run-manifest-and-output-status) |
| `publish` | Publish and reproduce a run | Publish a run to a folder or Google Drive, fetch it, and reproduce it from nothing | [16](#16-publish-and-reproduce-a-run) |

The synthetic voting example (`src/notebook_project/analysis.py`,
`notebooks/example_report.py`, `examples/data/`) is a demonstration, not a feature to
copy. Replace it with your own analysis.

All paths are relative to the repository root. Package code lives in
`src/notebook_project/`; call that `pkg/` below.

---

## 1. Report registry

Declares every report once: its notebook, how its parameters differ from the notebook's
literal defaults and the artifacts it must produce. Notebooks, the runner, the
exporter and snapshots all read this one file.
A location that leaves the project (`../data`) is measured from the main checkout when the
project is a Git worktree (`shared_root`, `location_base`); the README describes it.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.project` (with `ignore_patterns`: `.DS_Store` and `._*` are never inputs or outputs) |
| Copy, then edit | `pkg/config.py` (`TemplateReport`, the library's `DocumentReport` with the input sources and guide location, and this project's subclass of `DocumentReportRegistry`) |
| Project-owned | `config/reports.toml` (your reports; keep the `[snapshot]` table) |
| Tests | `tests/test_registry.py`, `tests/test_runner.py` (covers loading), `tests/test_worktree.py` |
| Dependencies | `civic-notebook-tools[runner]` |

To add a report: add one `[reports.<id>]` table and its notebook. No other edit is
needed, including for snapshots.

## 2. Notebook runner

Runs a report in a temporary directory through `BaselineRunner.execute_run` (the code a snapshot
capture uses), which executes the tracked Jupytext source with Papermill in a temporary kernel
spec, exports the report and seals the exports with a manifest (`civic_notebook_tools.provenance.seal`). Only when the run
has succeeded are its files copied into `<output_root>/<report id>/` and the manifest copied in
last. The manifest holds no absolute paths: parameters, Git state, input hashes, lock and tool
versions and a `complete`/`mixed`/`failed` status. The run refuses to start when the installed
packages differ from `poetry.lock`. A project changes how a run goes by overriding methods of its
`Runner` subclass.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.runner` (the run and the `execute` and `clean-exports` commands), `civic_notebook_tools.snapshot.temporary` |
| Copy, then edit | `pkg/runner.py` (the project's subclass of `Runner`), `ProjectRun` in `pkg/commands.py` |
| Project-owned | `[project.scripts]` and `[tool.poe.tasks]` in `pyproject.toml` |
| Tests | `tests/test_runner.py`, `tests/test_notebook.py` (opt-in integration) |
| Depends on | 1 Report registry, 3 Kernel, 7 Exporter, 8 Snapshots (`execute_run` and the adapter), 15 Run manifest (the library's `seal` and `lockcheck`) |
| Python packages | `civic-notebook-tools[runner]` |

Commands: `poetry run poe execute | clean-exports` (`python -m notebook_project.commands`, also installed
as the `notebook-project` script). `execute` runs every report unless `--report` names one, and refuses a notebook
whose `REPORT_ID`, `OUTPUT_ROOT` or `TEMPLATE_NOTEBOOK_PATH` default points at another report.
`clean-exports` needs `--report`.

## 3. Local kernel with network guard

A kernel entry point that allows only loopback sockets, so a report cannot
accidentally reach the network. It is an accident guard, not a security sandbox.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.snapshot.kernel` |
| Used by | 2 Notebook runner, 8 Snapshots (both write a kernel spec pointing at it) |
| Dependencies | `ipykernel` |

## 4. Report display contract

How a notebook marks report content: Markdown text, tables (as portable Markdown and
TSV) and figures, carried as a versioned MIME output that the exporter reads.
Anything not marked is not exported. Tables may be DataFrames or pandas Styler objects;
named previews publish a numbered table when given a name.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.authoring.report_display`, with its tests |
| Depends on | 1 Report registry |
| Dependencies | `civic-notebook-tools[authoring]`; `pandas` for tables (Styler tables also need `jinja2`) |
| Used in notebooks as | `from civic_notebook_tools.authoring.report_display import markdown, ReportDisplay, emit` |

## 5. Figure manager

Numbers figures, requires a semantic name and alt text (`render(fig, name, alt_text=)`) for each, renders PNG payloads
through the display contract, and closes figures. Rendering a name again (rerunning its
cell) replaces it and keeps its number; two outputs with the same name in one report are
rejected at export.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.authoring.figures`, with its tests |
| Depends on | 1, 4, 15 Run manifest (a figure written outside a full run marks the output directory `mixed`) |
| Dependencies | `civic-notebook-tools[authoring]` |

## 6. Markdown templates and data guide

Tagged Markdown cells (`markdown-template:<name>`) filled with computed values using
restricted placeholders, `deferred-markdown:<name>` slot cells whose text is produced by
a later cell (a summary near the top that needs later numbers), and
`data-guide:<name>` cells, in notebook order (with `guide-slot:<name>` cells to place one elsewhere), that become a companion Data and Methods Guide.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.authoring.report_templates`, `civic_notebook_tools.authoring.deferred_markdown` (slots; the `deferred_markdown()` call itself is in `civic_notebook_tools.authoring.report_display`), with their tests |
| Tests | `tests/test_deferred_markdown.py` (slots in an export; needs feature 7) |
| Dependencies | `civic-notebook-tools[authoring]` |
| Depends on | 4 Display contract (for deferred slots) |

Conventions for the cells are in [AGENTS.project.md](../AGENTS.project.md) (Report and export
boundary).

## 7. Report exporter

Writes a report from the notebook's cells and what they displayed (the notebook's last cell
calls `InteractiveReport.write`) as Markdown, DOCX (through Pandoc),
semantic PNG files and TSV tables, filtering to only the identified outputs. Figures and tables are
not listed in the registry: each is written where the notebook renders it, and the manifest records
every file written. The report files (and the guide's, when it has one) are checked.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.export`: `report_export`, `data_methods_export` (the one Pandoc call, DOCX finishing and the guide's Title style), `interactive_report` (export from a notebook session) and `report` (the report fields), with their tests |
| Copy, then edit | `pkg/interactive_report.py` (the session with this project's registry; override `export_documents` to change the files), `TemplateReport` in `pkg/config.py` |
| Tests | `tests/test_export_wiring.py` |
| Depends on | 1, 4, 6, 15 Run manifest (for the interactive session) |
| Python packages | `civic-notebook-tools[export]` |
| External tool | Pandoc, for DOCX |

## 8. Repeatable baselines (`snapshot`)

Runs every registered report in the real project (with a scratch directory
for the generated notebook and exports), keeps the kernel spec, report config and
lockfile in the capture and records the Git state and the input hashes, verifies the result,
compares two captures, writes an offline HTML review, and lets you explicitly accept
a reviewed capture as the new baseline. Normal use:

```bash
poetry run poe snapshot capture          # first baseline
poetry run poe snapshot accept
# edit, then:
poetry run poe snapshot repeat --open    # capture, compare with accepted, open review (--report: that report only)
poetry run poe snapshot accept           # when you are happy
```

Commands and behavior: `poetry run poe snapshot help` and the "Snapshots and baseline
review" section of the README.

A capture executes each run through `BaselineRunner.execute_run`, which runs the notebooks of one run in a
scratch directory and exports the report; `prepare_kernel` writes the kernel spec it uses. A
project can call both to execute a single run (set `adapter.log_output = False` to silence the
notebook's own output) with the same code the snapshots use. `execute_run` refuses to start unless
the run's exports are empty, and then calls `finalize_exports(label, exports)`, a hook an adapter
may override to add what describes the run (such as a manifest) so every run has it.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.snapshot` (the `snapshot` extra) and `civic_notebook_tools.commands` |
| Copy as is (wiring) | `pkg/commands.py` (the command groups the project takes), `pkg/snapshot_adapter.py` (binds the library's adapter to the project's report registry) |
| Project-owned | `config/reports.toml` (reports, the `[snapshot]` comparison policy and the optional `[snapshot.cleanup]` retention setting and `directory`, where captures are kept) |
| Ignore rules | `/.snapshots/` and `.snapshot-work-*/` in `.gitignore` |
| Script entry | `snapshot = "notebook_project.commands:snapshot"` in `[project.scripts]` |
| Poe task | `check-full = ["check", {cmd = "snapshot repeat"}]` |
| Tests | `tests/test_snapshot.py` (the wiring; the tool is tested in the library) |
| Agent rules | "Baselines and validation" section of `AGENTS.project.md` |
| Depends on | 1 Registry, 3 Kernel, 7 Exporter (and through it 4 and 6), 15 Run manifest |
| Python packages | those of the `snapshot` extra |

Notes for adopters:

- An existing capture is verified against the exports its manifest records, so code that requires a new export can
  still be compared with it. `capture` and `accept` call `verify(..., complete=True)`, which requires every export
  the code requires; an adapter that overrides `verify` must pass `complete` through.
- A project that uses the registry feature sets `registry_class` on its adapter and needs nothing
  else. A project with its own configuration format subclasses the library's
  `snapshot.base.SnapshotBase` instead, reads its own config (use `parse_snapshot_settings` for
  the `[snapshot]` table), supplies the members listed in the `SnapshotBase` docstring, and sets
  that class as `adapter_class` in `commands.py`. Override `kernel_module` and
  `kernel_environment` if your kernel entry point differs; a capture keeps the kernel spec it ran
  with. Report ids must not clash with the capture's fixed names (`project`, `jupyter`,
  `manifest.json` ...; `check_report_ids`). Name a report's files yourself in `report_files_for`.
- To change a command or add an option, override the method of the same name, or
  `configure_<command>`, in the `SnapshotCommands` subclass in `commands.py`.
- If your project needs a different setting (kernel name, extra ignored package
  fields, ignored table columns, a review warning), override the matching hook in a
  subclass instead of copying the library's code.
- An existing project that already has an older baseline runner: bring every
  file above, then run `poetry run poe snapshot capture` and `accept` to start a new
  baseline. Old capture layouts are not migrated.
- Verify the update with `poetry run poe check` (includes the snapshot tests on a
  synthetic project), then a real `snapshot capture` and `snapshot repeat` on your
  project.

## 9. Notebook source sync

Track the Jupytext percent-format `.py` source and treat `.ipynb` working copies as
local, ignored files.

| Role | Files |
| --- | --- |
| Copy as is | `jupytext.toml` |
| Project-owned | `notebooks/` (your notebooks) |
| Ignore rules | `*.ipynb` in `.gitignore` |
| Library | `civic_notebook_tools.notebooks` (the `materialize`, `sync`, `notebook` and `vscode` commands) |
| Copy, then edit | `ProjectNotebooks` in `pkg/commands.py` (the report registry, and any different kernel name or VS Code settings) |
| Poe tasks | `materialize`, `sync`, `notebook`, `vscode` in `pyproject.toml` |
| Tests | `tests/test_several_reports.py` (the wiring; the commands are tested in the library) |
| Depends on | 1 Report registry |
| Python packages | `civic-notebook-tools[notebooks]`; the `notebook` group adds `jupyterlab` |

`poetry run poe vscode` sets up VS Code for the checkout; see "Using VS Code" in the README.

| Role | Files |
| --- | --- |
| Library | `NotebookCommands` in `civic_notebook_tools.notebooks`; a project changes `vscode_settings` or `vscode_extensions` |
| Ignore rules | `.vscode/` in `.gitignore` |
| Agent rules | "Setting up a worktree for VS Code" in `AGENTS.project.md` |

## 10. Checks, hooks and CI

Ruff and MyPy (`check-static`), tests and a repository hygiene check (`check`); `check-full` adds a snapshot repeat. Hooks run the
static checks before commit and the full `check` before push. In the template itself, the tests
also compare the example reports' Markdown and tables with committed copies; setup removes that
test from a clone.

| Role | Files |
| --- | --- |
| Copy as is | `.pre-commit-config.yaml`, `.github/workflows/check.yml` |
| Project-owned | `[tool.poe.tasks]`, `[tool.ruff]`, `[tool.mypy]` and `[tool.pytest]` in `pyproject.toml` |
| Library | `civic_notebook_tools.devtools` (the `hygiene` and `versions` commands), added by `DevToolCommands()` in `pkg/commands.py` |
| Poe tasks | `hygiene`, `versions` |
| Template-only tests | `tests/template/test_expected_outputs.py` and `tests/template/test_expected_outputs/`, and the `update-expected` task marked `# template only` in `pyproject.toml` (setup removes it) |
| Python packages | dev group: `pytest`, `mypy`, `ruff`, `poethepoet`, `pre-commit`; `pytest-regressions` (used by the template-only test) |

Hooks are installed per clone with `poetry run poe enable-hooks`.

## 11. Project setup

A standard-library script that renames and configures a cloned project, installs the
locked environment, enables hooks and materializes the example notebook.

| Role | Files |
| --- | --- |
| Copy as is | `scripts/setup_project.py` |
| Tests | `tests/template/test_setup_project.py` (setup deletes `tests/template/` from a clone) |
| Documentation | `docs/CLONING.md`, "Start a new project" in `README.md` |
| Creates | `docs/VENDORED_FEATURES.md` in the new clone (see [Tracking what a project has vendored](#tracking-what-a-project-has-vendored)) |
| Depends on | `docs/FEATURES.md` (its feature table is the list of IDs recorded) |
| Ignore rules | `/.project-setup.json`, `/poetry.toml` |

## 12. Agent instructions and design docs

Conventions for reproducible analysis, written for coding agents and people: input
identification, notebook authorship, the report/export boundary, baselines, and repository
hygiene. Includes the copy-then-generalize import policy.

| Role | Files |
| --- | --- |
| Copy, then edit | `AGENTS.project.md` (becomes the project's `AGENTS.md`; fill in its project context), `docs/IMPORTING.md` |
| Template-only | `AGENTS.md` (rules for maintaining the template), `docs/DESIGN.md` (keep your own version) |

The template keeps its maintainer rules in `AGENTS.md` and the rules for every analysis
project in `AGENTS.project.md`; setup moves the latter over `AGENTS.md` in a clone, so a
clone starts with only the rules that apply to it. A project that already has an
`AGENTS.md` keeps its own project rules and merges in the sections it wants from
`AGENTS.project.md` (for example "Preserve reproducibility" or "Notebook authorship")
instead of replacing the file.

## 14. Project README

How to run and maintain a project from the template: the commands, where data and outputs
live, interactive and automated runs, the report authoring contract, checks and
baselines. It documents the template's example; replace its overview with your own.

| Role | Files |
| --- | --- |
| Copy, then edit | `README.project.md` (becomes the project's `README.md`; replace the overview) |
| Template-only | `README.md` (what the template is and how to start from it) |
| Depends on | the features it describes: keep the sections for the features your project took |

## 13. Table metadata

A `Table` object records the ordered columns a published table promises, checks a
DataFrame against that promise, and renders the same column descriptions for
documentation, so the description stays next to the calculation that produces the field.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.authoring.table_metadata`, with its tests |
| Tests | `tests/test_table_metadata.py` (the example notebook uses its contracts) |
| Depends on | none (standard library; the frames you check are `pandas`) |
| Dependencies | `civic-notebook-tools`, `pandas` |

## 15. Run manifest and output status

A report's output folder carries a `manifest.json` that says what produced it and whether it
is one run's output: `complete`, `mixed` or `failed` (`unsealed` while a run is in progress) (see "Execute and export" in
`README.project.md`). `run_manifest` (in the library) reads and writes it, publishes a run's files, marks
a folder `mixed`, and holds the manifest's `SCHEMA_VERSION` and kinds (`RUN`, `INTERACTIVE`) so every writer uses the same ones; `git_provenance.py` records the Git state; `lockcheck.py` compares the
installed packages with `poetry.lock`; `seal.py` writes the manifest into a run's exports (the
adapter calls it from `execute_run`'s `finalize_exports` hook) and compares a folder with it;
`input_files.py` is how a notebook says which input files it read: it records their hashes in a
partial manifest (status `unsealed`) in the exports as they are read, and the seal takes `inputs` from
that (and nothing else) when it writes the real manifest. `unredacted.py` finds the inputs that sit under a directory marked `.unredacted`, which the
manifest lists as `unredacted_inputs` (publishing, feature 16, refuses a run that lists any).

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.provenance` (`run_manifest`, `git_provenance`, `lockcheck`, `seal`, `unredacted`, `input_files`, `input_sources`: where each input came from, off unless a report sets `input_sources`), with its tests |
| Used by | 2 Runner, 5 Figure manager, 7 Exporter (`pkg/interactive_report.py`), 8 Snapshots (`pkg/snapshot_adapter.py` calls `Sealer`) |
| Tests | `tests/test_runner.py`, `tests/test_export_wiring.py`, `tests/test_adapter_input_sources.py` |
| Config | optional `[tool.notebook-project] unlocked_packages` in `pyproject.toml`: packages the lock check skips |
| Depends on | `civic-notebook-tools` |

With a project's own runner: run the report with `execute_run` (the adapter seals it), mark the
folder's manifest failed, call `publish_files(produced_dir, destination, previous_manifest)`,
copy the manifest in last, and have any later writer into the folder call `mark_mixed`. Treat
only `complete` as one run's output.

## 16. Publish and reproduce a run

`poe publications` publishes a sealed run folder to a location (a folder, or Google Drive) with
version history, fetches it back checked against `publication.json`, verifies and rolls back.
`poe data` publishes and fetches the input files a run read. `poe reproduce` and `poe checkout-run`
rerun a pulled run from the commit and lockfile its manifest names and compare the result
(`poe compare-exports`, which uses the snapshot comparison engine). `poe reproduce` reruns in a temporary folder
(`TMPDIR`), deleted after an identical result, and downloads the data a publication names unless given
`--input-root`. `poe build-and-publish` and `poe reproduce-published` chain the publish and check steps. `scripts/bootstrap.sh` and
`scripts/bootstrap.py` do all of it from nothing with one `curl` line. A report's guide can carry that
line: the runner resolves the report's own `guide_location` (a `[storage] guide_location` is refused) into the notebook
parameter `REPRODUCE_PUBLICATION`, and reservations (`poe publications reserve`) let a snapshot's guide name its
own address. A location may declare `report`, the one report it holds; `publications` then reads the report from
the location or the location from `--report`. A named location that is updated in place (`mode = "update"`) and has
no `report` is refused by every `publications` subcommand and `build-and-publish`; data and `new` locations need
none. `build-and-publish` deletes nothing before its run. There is no default location:
a command that names neither is refused, as is a config that sets `[storage] default` or `data_default`, and
`data push` / `data pull` without `--to` / `--from` use the `data` of the report's location. A push over another report's publication is refused unless `--replaces` names its earlier id;
`build-and-publish` checks that before it rebuilds, and a guide does not link to another of the project's reports. A push, a data push and
a comparison refuse a run made by another report, and a bare word that names no location is an error (a folder is
given as a path such as `./name`), so a misspelled name does not publish into a new folder. On Google Drive every
published file is locked against edits (`lock = false` on a location turns that off); `publications lock` and
`unlock` change it, `verify` names unlocked files, and `build-and-publish` runs `verify` after its push.
`build-and-publish` publishes the input data to the location's `data` location before it pushes the report.
Every check is on unless turned off: compare the run with what the location holds now (only the files a push
would send) and ask before publishing a change (`--no-compare-published`), publish the data (`--no-push-data`
checks it instead), push strictly (`--allow-extra-files`) and rerun what was published (`--no-check-reproduce`).
`--all`, or `--report` repeated, publishes several reports in turn, each to its `guide_location`.

`push`, `reserve`, `pull`, `data push` and `data pull` print a `Link:` to the folder: a `file://` URL for a folder
on this computer, the folder's page for Drive. A new kind of place registers its link with `folder_link.register` and how it is opened with `register_backend`.

A location may list `ignore` (files in the folder that are not ours, never reported as left over) and `copies`
(extra name = published file): a push writes the file under the extra name too, so an existing link to that name
shows the current version. `lock`, `unlock` and `verify`'s lock check cover copies, but a copy is not in
`publication.json`: `verify` does not compare its content and `rollback` does not restore it.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.reproduction` (`compare-exports`, `reproduce`, `checkout-run`, `build-and-publish`, `reproduce-published`), `civic_notebook_tools.storage` (locations in folders, publications, the `publications` and `data` commands, guides, reservations), `civic_notebook_tools.gdrive` (Google Drive locations, `gdrive-login`, `gdrive-token`) and `civic_notebook_tools.commands.labels`, with their tests |
| Copy as is | `pkg/labels.py` (the hosted scripts look for it), `scripts/bootstrap.sh`, `scripts/bootstrap.py` |
| Project-owned | `pkg/publishing.py` (the repository, the report registry the commands read, the publication generator, `run_report`, `gdrive.enable`); `[storage]`, `[locations.*]` (`report`) and `[reports.<id>] guide_location` in `config/reports.toml` |
| Edit | the repository in `pkg/publishing.py`, `scripts/bootstrap.sh` and `scripts/bootstrap.py` (three places) |
| Wire in | `import` of `pkg/publishing` in `pkg/__init__.py` (so every command can open Drive); `PUBLICATIONS`, `DATA`, `ProjectReproduction` and `GoogleDriveCommands` in `pkg/commands.py`; the `build-and-publish`, `reproduce-published`, `publications`, `data`, `reproduce`, `checkout-run`, `compare-exports`, `gdrive-login` and `gdrive-token` tasks in `pyproject.toml`; a `REPRODUCE_PUBLICATION` parameter and guide cell in the notebook |
| Tests | `tests/test_publishing_wiring.py`, `tests/test_storage_sealed.py`, `tests/test_temporary.py`, `tests/test_bootstrap_script.py`, helpers in `tests/publication_helpers.py`, `tests/demo_project.py` and `tests/conftest.py`; the `pythonpath = ["."]` pytest setting; `tests/template/test_publishing_end_to_end.py` runs the publishing commands on a copy of the template (template only) |
| Depends on | 15 Run manifest (the run's `complete` status, inputs, git and lock hashes), 1 Report registry (`output_directory`, `location_base`), 8 Snapshots (`compare` reuses the comparison engine) |
| Python packages | optional `storage` group: `google-api-python-client`, `google-auth-oauthlib` |

The Google libraries are imported only when a Drive location is used; the library tests Drive against
an in-memory stand-in for its API.

A guide's line runs `scripts/bootstrap.sh` and `scripts/bootstrap.py` as they were at the tag
`GUIDE_REPRODUCE_REF`, not as they are now. After taking a change to either script (more than a
comment), cut your repository's next `reproduce-vN` tag, push it, and point `GUIDE_REPRODUCE_REF` in
each notebook at it; never move a tag a published guide uses. In particular, a script from before
linked inputs cannot download them (see "Where each input came from" in the README).

---

## 17. Remove a worktree with its environment

`poetry run poe worktree-remove NAME_OR_PATH [--force] [--delete-branch]` removes a linked Git
worktree and the Poetry environment made for it, which `git worktree remove` alone leaves behind.
See "From a Git worktree" in the README.

| Role | Files |
| --- | --- |
| Library | `civic_notebook_tools.devtools` (the `worktree-remove` command), added by `DevToolCommands()` in `pkg/commands.py` |
| Poe task | `worktree-remove` |
| Agent rules | "Worktrees" in `AGENTS.project.md` |
| Depends on | nothing else here; Git and Poetry on `PATH` |

## Tracking what a project has vendored

Each project that copies features keeps `docs/VENDORED_FEATURES.md`. It is the
project's local record of which template features it has, where they came from, and
when they were last updated. Create it the first time a feature is taken:

```markdown
# Vendored template features

Template: <template repository URL>
Features are described in the template's docs/FEATURES.md.

| Feature ID | Template commit | Updated | Local changes |
| --- | --- | --- | --- |
| registry | <template hash> | <date> | none |
| baselines | <template hash> | <date> | snapshot_adapter.py: kernel name |
```

- **Template commit** is the template commit the files were copied from (the full
  hash is better than an abbreviation if the project may fetch more than a few
  commits). All files of a feature share one commit.
- **Updated** is the date of that copy.
- **Local changes** names any file of the feature the project edited after copying,
  and why. Write `none` when there are none. Prefer a subclass or configuration over
  editing a **copy as is** file.
- `./scripts/setup_project.py` creates this file in a new clone, listing every feature
  in the table above at the template commit the clone was made from, with the
  clone's `origin` URL as the template. It does not overwrite an existing file.
- For a project cloned before this existed, find the starting commit with
  `git merge-base HEAD template/main` (when the history is shared) or the project's
  first commit message, or ask the owner.

### When asked to "update the X feature"

1. Find X in the [feature list](#feature-list) and read its section for the file list,
   dependencies, tests, config and ignore rules. Read the row for X in
   `docs/VENDORED_FEATURES.md`. If there is none, create it using the commit rule
   above.
2. `git fetch template`, then see what changed since the recorded commit:
   `git log --oneline <recorded>..template/main -- <files>` and
   `git diff <recorded> template/main -- <files>`. Read the template's changed docs,
   especially the section for X, for interface changes.
3. Check the project's local changes against the template diff before copying.
   Replace **copy as is** files; merge **project-owned** files by hand; carry local
   changes forward or move them to a subclass or configuration.
4. If a dependency feature (see the module graph) changed in a way X needs, update it
   too and record it. Do not update unrelated features in the same change.
5. If the diff changes a command, flag, config key or output layout, tell the owner
   and wait for approval before applying it ([IMPORTING.md](IMPORTING.md)).
6. Add or update the tests, config, ignore rules, scripts and packages the section
   lists. Run `poetry run poe check`, then the feature's own verification step.
7. Update the row (commit, date, local changes), and commit as
   "Update X feature from template <short hash>". Report what changed, what was
   merged by hand, and what was not tested.

## Module dependency graph

Which package modules import which (derived from the code; check it with
`grep -n "^from \." src/notebook_project/*.py`):

```text
config.py            (no package imports)
__init__.py        -> publishing
publishing.py      -> config, runner (on demand)
labels.py            (no package imports)
interactive_report.py -> config
runner.py          -> config, snapshot_adapter
snapshot_adapter.py-> config
commands.py        -> config, publishing, runner, snapshot_adapter
```

The snapshot tool and its kernel are in the library (`civic_notebook_tools.snapshot`). A feature
needs every module in its row of the graph, so adopting snapshots alone means also bringing
`config.py` and the library with its `authoring` and `snapshot` extras.

## Keeping this file accurate

In the template, when a feature's files move, a module gains an import, a feature is
added or removed, or an interface changes, update this file in the same commit. A
wrong file list defeats its purpose. The check is cheap: for each section, `git ls-files`
every listed path and confirm the module graph with `grep -n "^from \." src/notebook_project/*.py`.
