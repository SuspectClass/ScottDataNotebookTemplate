# Reproducible data notebook template

A template for reproducible data notebook analyses, with a working example built on entirely
synthetic voting participation data. It collects best practices and tools for notebooks that
someone else can rerun from preserved inputs, code, configuration and a documented environment:
a report registry, a run tool, an exporter, a repeatable-baseline tool, table metadata and agent
instructions. Other projects copy it whole (start a new project below) or copy single features.

## Start a new project

Install Python 3 (3.11.5 or newer; the default `python3` is used), Poetry **2.x**, Git,
and Pandoc first. Then:

```bash
git clone <repository-url> my-analysis
cd my-analysis
./scripts/setup_project.py
```

Enter your project name when prompted. Setup configures the package name, turns
`README.project.md` into your `README.md` and `AGENTS.project.md` into your `AGENTS.md`,
installs the locked environment, enables hooks, and creates the local notebook.
It keeps the generic helper package and working synthetic example ready to use.
Internet access is needed for the initial dependency installation.

```bash
poetry run poe execute   # Generate the sample report
poetry run poe notebook  # Open and adapt the sample
```

Replace the example's inputs and analysis when ready. Describe your question and
input definitions in the project overview of your README. No package/import/notebook renaming
is required. See [adaptation notes](docs/CLONING.md) for later development guidance.


## Run the example

```bash
poetry run poe execute   # write the example report to exports/synthetic-voting/
poetry run poe notebook  # open the notebook
poetry run poe check     # lint, types, tests and a smoke run
```

[README.project.md](README.project.md) is the full guide to running and maintaining a project from this
template, and becomes your README.md when you run setup.

## Reproduce or publish a run

The example can publish a run to a folder or Google Drive and reproduce it with one command (the guide's
"Reproducibility check"). The full instructions are in [README.project.md](README.project.md#publish-and-reproduce-a-run).
Links printed by the tools point at the two sections below, which are the same in a project's README.md.

### Prerequisites

Python 3.9 or newer (only for the setup script), Git, Poetry 2.x and Pandoc:
[README.project.md](README.project.md#prerequisites).

### Google Drive

Publishing to Drive needs your own OAuth client: [README.project.md](README.project.md#google-drive).

### A folder that is not shared publicly

[README.project.md](README.project.md#a-folder-that-is-not-shared-publicly).

## Take a single feature

To take or update one feature (for example the repeatable baseline tool) in an existing project, see
[the feature list](docs/FEATURES.md). It names each feature's source files, tests and dependencies, and
how a project records what it has copied.

## What is template-only

A clone keeps everything except these, which describe the template itself:

- `README.md` (this file) and `AGENTS.md`: replaced by `README.project.md` and `AGENTS.project.md`.
- [`docs/DESIGN.md`](docs/DESIGN.md): the lasting design decisions and the release acceptance test.

## Releasing

Besides the acceptance test in [`docs/DESIGN.md`](docs/DESIGN.md), check whether the hosted reproduce script changed
since the latest `reproduce-v*` tag (`git diff <tag> -- scripts/bootstrap.sh scripts/bootstrap.py`). If it did, create the
next tag and point `GUIDE_REPRODUCE_REF` in `notebooks/example_report.py` at it. Published guides name the script by that
tag, so a tag is never moved once a guide uses it.

## Development references

- [AGENTS.md](AGENTS.md) for maintaining the template, and [AGENTS.project.md](AGENTS.project.md) for the rules that apply to every project.
- [Adaptation notes](docs/CLONING.md), [importing tools](docs/IMPORTING.md) and [the feature list](docs/FEATURES.md).

Template conventions version: **1**. Inspired by
[Collegica's Python for Reproducible Research](https://www.collegica.org/python/reproducible-research/).
