# Start another analysis

1. Clone this repository into a new directory.
2. Run `./scripts/setup_project.py` there and enter your project name.

Install Python 3 (3.11 or newer), Poetry 2.x, Git, and Pandoc before setup. The script installs
locked dependencies, enables this clone's hooks, and materializes the example.
It also writes `docs/VENDORED_FEATURES.md`, recording the template commit each
template feature came from, so a later "update the baselines feature" request has a
starting point; see [FEATURES.md](FEATURES.md).
It requires network access during dependency installation. After setup, use
`poetry run poe execute` or `poetry run poe notebook`.

The generic `notebook_project` package and `notebook-project` command remain useful
in any analysis; you do not need to rename imports, notebooks, report IDs, or tests
to get started. `--name "My Analysis"` avoids the prompt. `--no-install` configures
files only; use the README's manual setup afterward. Setup records completion in
`.project-setup.json`; a normal rerun leaves a completed clone alone. If installation
fails before completion, fix the error and rerun.

## When replacing the example

Describe the new question and input definitions in README.md and update the marked
project context in AGENTS.md. Adapt the notebook, analysis helpers, report config,
and expected results together. Keep an offline synthetic smoke case for CI, and
replace the validation record with evidence from your project. Private inputs stay
outside Git. Library origins remain documented for future maintenance.

The optional package/notebook renaming that an experienced maintainer might choose
is a separate refactor, not a setup requirement. Cloud publication and remote Git
configuration are separate actions as well.

Clone into `<name>/code` if you keep data, snapshots and exports beside the repository
(see the README, "Where data, outputs and snapshots live").

## Reconstruct a preserved run

A run's `snapshot/source/` contains executable package/notebook/config sources,
README, AGENTS, `pyproject.toml`, and `poetry.lock`. The manifest records the names and
hashes of the inputs; retrieve the original files. Reconstruct to a new directory; never run in or overwrite
the capture itself. Install Python/tool versions from its manifest, install the
lockfile into a fresh Poetry environment, and invoke `execute` using the preserved
input root and effective parameters from the manifest. Point output elsewhere.
The source snapshot is sufficient for report execution but intentionally omits Git
history, private environment variables, and development tests/docs beyond the core
README/AGENTS. Preserve the full Git revision too for development checks and history.

Compare analytical artifacts and provenance separately. Input/source/lock hashes
must match the preserved manifest; a different interpreter install path or new run
ID is expected. Exact PNG equality can be affected by fonts/platform/library changes;
do not weaken equality just to obtain a pass. Recreate the original environment or
record and review the difference. A copied snapshot alone does not recreate an OS.

Local baselines are write-once by convention, not protected storage. Back them up
and restrict access appropriately when real inputs are used. A publication can link
a source commit/tag, input manifest, and version-specific Zenodo DOI through one run
ID; private inputs need a separate authorized retrieval path. No cloud upload or
publication happens automatically.


Snapshot-manager captures keep only the report config and `poetry.lock` (under
`project/`, with the kernel spec in `jupyter/`) and record the Git state and the input hashes, rather than the single-report
runner's full `snapshot/source/` copy above. Get the code from the recorded Git
revision, and the inputs by their recorded names and hashes; `snapshot verify`
reports whether the input files on disk still match. Report defaults and modes belong
only in `config/reports.toml`; new reports do
not require a second registration with the snapshot manager. See `poetry run poe snapshot help`.
