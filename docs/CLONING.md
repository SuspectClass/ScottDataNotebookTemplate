# Start another analysis

1. Clone this repository into a new directory.
2. Run `./scripts/setup_project.py` there and enter your project name.

Install Python 3 (3.11.5 or newer), Poetry 2.x, Git, and Pandoc before setup. Keep the clone in a path
without spaces (setup refuses such a path): with a `.venv` inside the clone, the installed console
scripts name its Python by its full path and cannot start if that contains a space. The script installs
locked dependencies, enables this clone's hooks, and materializes the example.
It also writes `docs/VENDORED_FEATURES.md`, recording the template commit each
template feature came from, so a later "update the baselines feature" request has a
starting point; see [FEATURES.md](FEATURES.md). Setup also turns `README.project.md` and
`AGENTS.project.md` into the clone's `README.md` and `AGENTS.md`, so the clone starts
with only the project's instructions, not the template's maintainer rules.
Tests of the template itself live in `tests/template/`, which setup deletes.
It requires network access during dependency installation. After setup, use
`poetry run poe execute` or `poetry run poe notebook`.

The generic `notebook_project` package and `notebook-project` command remain useful
in any analysis; you do not need to rename imports, notebooks, report IDs, or tests
to get started. `--name "My Analysis"` avoids the prompt. `--no-install` configures
files only; use the README's manual setup afterward. Setup records completion in
`.project-setup.json`; a normal rerun leaves a completed clone alone. If installation
fails before completion, fix the error and rerun.

## When replacing the example

Add your own report first (README, "Add a second notebook"), then delete the example's notebook
and its tables in `config/reports.toml`, including the `report =` line of `[locations.official]`.

Describe the new question and input definitions in the overview of README.md and the
project context of AGENTS.md (setup made them from `README.project.md` and
`AGENTS.project.md`, so they hold only project rules). Adapt the notebook, analysis helpers, report config,
and expected results together. Keep an offline synthetic smoke case for CI. Private
inputs stay outside Git.

The optional package/notebook renaming that an experienced maintainer might choose
is a separate refactor, not a setup requirement. Cloud publication and remote Git
configuration are separate actions as well.

The hosted reproduce scripts name the repository they are fetched from. Setup sets it to the clone's GitHub
`origin` (or `--repository OWNER/NAME`) in `scripts/bootstrap.sh`, `scripts/bootstrap.py` and
`src/notebook_project/storage/bootstrap.py`, and tells you when it found none. Once the repository is pushed (and
public, or readers use a token), create the tag the guide uses: `git tag reproduce-v1 && git push origin reproduce-v1`.

Clone into `<name>/code` if you keep data, snapshots and exports beside the repository
(see the README, "Where data, outputs and snapshots live").

## Reconstruct a preserved run

A run's `manifest.json` records the Git commit it started from (and whether the tree was
clean), the names and hashes of the inputs, the effective parameters, and the tool
versions. Check out that commit, retrieve the original input files, install the Python
and tool versions from the manifest and the lockfile into a fresh Poetry environment, and
invoke `execute` with the manifest's input root and parameters. Write the output elsewhere
(`--output-root`) so the original directory is not overwritten. A run from an unclean tree
cannot necessarily be reproduced from its commit alone; the manifest lists the changed files.

Compare analytical artifacts and provenance separately. Input and lock hashes
must match the manifest; a different interpreter install path or new run
ID is expected. Exact PNG equality can be affected by fonts/platform/library changes;
do not weaken equality just to obtain a pass. Recreate the original environment or
record and review the difference. A copied snapshot alone does not recreate an OS.

Local baselines are write-once by convention, not protected storage. Back them up
and restrict access appropriately when real inputs are used. A publication can link
a source commit/tag, input manifest, and version-specific Zenodo DOI through one run
ID; private inputs need a separate authorized retrieval path. `poe publications` can publish a run and `poe reproduce` check it (README, "Publish and reproduce a run"). No cloud upload or
publication happens automatically.


Snapshot-manager captures keep only the report config and `poetry.lock` (under
`project/`, with the kernel spec in `jupyter/`) and record the Git state and the input hashes, rather than the single-report
runner's manifest above. Get the code from the recorded Git
revision, and the inputs by their recorded names and hashes; `snapshot verify`
reports whether the input files on disk still match. Report parameters belong
only in `config/reports.toml`; new reports do
not require a second registration with the snapshot manager. See `poetry run poe snapshot help`.
