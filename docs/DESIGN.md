# Template design and contracts

The lasting design decisions behind this template, and why they were made. README
covers how to use it; this file covers what must stay true when changing it.
Inspired by [Collegica's Python for Reproducible Research](https://www.collegica.org/python/reproducible-research/),
adopted selectively alongside Poetry/Poe.

## Scope

This is a repository template, copied and renamed for each new analysis (see
[CLONING.md](CLONING.md)). It is not a released framework, generator, or plugin
system. It contains a working synthetic example, reusable helpers, explicit
commands, and verification automation. Tools proven in other projects are imported
here by copying, then generalizing them ([IMPORTING.md](IMPORTING.md)).

These are deferred until a concrete report needs them: migrating existing projects,
a separately versioned shared package, a template generator, live API adapters,
redaction, remote storage of baselines (publishing a run is built in: README), Zenodo releases, statistical/modeling stacks, PDF output,
strict typing or schema frameworks, and formatter adoption.

**Experiment (branch `test/library`):** the report registry, the run-provenance modules and the
authoring modules (display, figures, tables, Markdown templates), the snapshot tool and publication storage (except
Google Drive) come from [CivicNotebookTools](https://github.com/SuspectClass/CivicNotebookTools) instead
of this repository. `pyproject.toml` pins it to a commit, which `poetry.lock` records, so change the
pin to take new library code. Replace the commit with a release tag once the library has releases.

## What "reproducible" means

The same input bytes (identified by hash), code, effective configuration, and documented
environment regenerate the same analytical results. Running on a second dataset is
a separate reuse test. Reproducing an answer does not establish that it is correct.

- Checksums identify inputs but cannot recover them. Preserve the original bytes,
  and document how an authorized reader obtains exact snapshots.
- Never rely on mutable URLs, current API responses, or editable working files as
  historical inputs. Fetching data is a separate step from running a report.
- Code is identified by the Git revision. A run records whether the working tree was
  clean (anything differing from HEAD: modified, staged or untracked non-ignored
  files), lists the changed files, and warns when it was not, so a result from
  uncommitted changes is not mistaken for one the revision can reproduce.

**Release acceptance test:** start from a clean checkout and preserved synthetic
inputs. Install the recorded environment and run twice into independent directories,
with fresh kernels and no network access. Compare the declared artifacts using
explicit equality and tolerance rules, and report provenance differences separately.
Verify that changing an input or an effective parameter is detected, and that a
renamed copy works. Repeating a run on the developer's existing kernel does not pass.

## Environment and layout

- **Installable `src/` package.** Notebooks and tests import the installed project;
  there are no `sys.path` patches or pytest `pythonpath` shortcuts.
- **Poetry 2.x with a committed lockfile, and Poe tasks for every command.** Hooks
  and CI delegate to the same tasks. Poe was chosen over Make to keep commands
  portable and next to the Python configuration.
- **No pinned Python.** Use the default `python3`; `requires-python` states only
  the minimum the code and its dependencies need (3.11.5: the
  code needs 3.11 for `tomllib`, and the fixed `soupsieve` releases need 3.11.5). Record the versions actually
  tested rather than claiming untested support.
- **Small dependency set.** Use pandas, Matplotlib, and the notebook
  execution/export stack. Pandoc is a documented system prerequisite. JupyterLab
  goes in the notebook group; lint, types, tests, and hooks go in dev.
- **Jupytext percent-format `.py` sources are tracked; `.ipynb` copies are
  generated.** `--sync` chooses by modification time, so it is not an authoritative
  source for automation. Automated runs materialize directly from the tracked
  source.
- **Generated and private paths are ignored, and a tracked-file check enforces
  this.** Ignore rules don't untrack files. Don't blanket-ignore CSVs or images,
  which would hide fixtures.

## Execution contract

1. Resolve an explicit project root and configuration. Never infer paths from an
   arbitrary working directory or a home directory.
2. Materialize a new notebook from source in scratch space; never overwrite an
   interactive working copy. Report files are written in place to
   `<output_root>/<report id>/`, whose manifest says whether the directory is `complete`,
   `mixed` or `failed`.
3. Execute with Papermill in a fresh kernel from the project environment, with an
   explicit working directory and a finite cell timeout. Inject the input root,
   output root, and materialized notebook path. The `parameters` cell holds only
   independent literal defaults, and is where those defaults live (the registry lists only a
   report's differences); derived values come after it so overrides apply.
4. Export only from a completed, validated run: every cell executed in order, no
   errors. Never export from live kernel state or from a notebook a kernel is still
   writing, because its on-disk outputs can be stale or partial.
5. Check the report files and mark the manifest `complete` only on success. A
   failure returns nonzero and marks the manifest `failed`, so an earlier run's files
   never look current.

## Report export contract

- Report outputs are identified explicitly through a versioned MIME payload that
  survives saving and reloading without a live kernel. Identity comes from semantic
  names, never from cell or output position.
- The notebook writes its own report: its last cell calls `InteractiveReport.write`, which
  attaches what each cell displayed in this run to the notebook's cells (read from the source
  file, so cell order, tags and Markdown come from the source) and gives the result to the
  exporter. The executed `.ipynb` is a record of the run, kept for diagnosis and capture
  evidence; the report is never built from it. The exporter removes code inputs and
  internal/template cells, and keeps ordinary report Markdown plus identified
  outputs, in notebook order. Logs, previews, parameters, and diagnostics are
  dropped. Tags do nothing unless the exporter implements and tests them.
- Markdown is the inspectable intermediate. DOCX is generated from it by Pandoc,
  with relative media links and semantic filenames. A missing Pandoc, missing
  rendered content, or a missing report file fails clearly.
- Report filenames and titles live in report configuration. Figures and tables are not listed
  anywhere: each is written where the notebook renders it, with its alt text, and the manifest
  records every file the run wrote. A missing or wrong output is found by comparing runs with a
  snapshot, not by a list that would name each output a second time. The generic exporter contains no
  project-specific assumptions.

## Comparison principles

- Compare the report content, tables, figures and every file the run wrote. Never
  compare raw DOCX ZIP bytes; compare document content and structure, and review
  layout manually when export changes materially.
- Normalize only documented incidental variation, such as timestamps and execution
  timing. Ignore row order only where it is explicitly irrelevant, and use numeric
  tolerances only where they are declared and reported.
- Report output equality and provenance equality separately. A changed input
  fingerprint is reported even when outputs match.
- Captures are immutable. Repeats create new candidates, and acceptance is always a
  separate explicit step. A missing baseline is an actionable failure, not a pass.
- Baselines are local and untracked, so CI never depends on them. CI runs `check`
  with synthetic inputs; `check-full` adds the local baseline repeat.
