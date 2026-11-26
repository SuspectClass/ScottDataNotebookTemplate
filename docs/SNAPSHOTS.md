# Snapshot commands and shared report registry

The snapshot manager uses a **copied** DeportationData BaselineRunner. Its source
hashes and patch are recorded in `SNAPSHOT_SOURCE.json` and `SNAPSHOT_RUNNER.patch`.
The adapter supplies project configuration; the copied manager owns the orchestration,
verification loop, comparison, diff viewer, acceptance and retention algorithm.

## Commands

```bash
poetry run snapshot help
poetry run snapshot help compare
poetry run snapshot capture [PATH]
poetry run snapshot verify [PATH]
poetry run snapshot compare [BASELINE CANDIDATE] [--open]
poetry run snapshot accept [PATH]
poetry run snapshot repeat [PATH] [--open]
poetry run snapshot cleanup [--keep 5] [--apply]
```

`--help` works too. Global `--project-root ROOT` and `--config RELATIVE_PATH` go
before the command. Capture and repeat take `--report ID` (all its modes) and optional
`--mode NAME` (one mode, requiring --report). Without selectors, run every registered
report and mode. There is no `--suite`, `html` subcommand or public `self-test`.

- `capture`: optional new destination; otherwise timestamp/unique suffix in
  `.snapshots/`. Updates `latest` only after a complete verified capture.
- `verify`: PATH defaults to `latest`.
- `compare`: zero paths compares `accepted` → `latest`; two paths compare explicit
  captures. One path is an error. Always writes JSON and HTML, printing the HTML path.
- `accept`: PATH defaults to `latest`. Verify before moving `accepted`; never execute.
- `repeat`: optional destination, capture everything (or explicit report/mode
  selection), update `latest`, compare with `accepted`. Never automatically accept.
- `cleanup`: dry-run by default; `--apply` deletes eligible captures after planning
  and validation. Keep newest N plus pointer targets; retain failed workspaces.

`latest` and `accepted` are visible relative symlinks under `.snapshots/`. Literal
`latest`/`accepted` path arguments also resolve to those links. Explicit ordinary paths
resolve from the project root. Missing links fail clearly; repeat verifies accepted
evidence before executing. Capture destinations must be new and outside all input
roots. Failures leave diagnostic workspaces without moving either alias.

JSON/HTML normally goes in the candidate capture. If candidate is accepted (including
when both aliases refer to the same capture), put reviews under `.snapshots/reviews/`
so accepted evidence is never changed. `--open` optionally launches the review;
otherwise no browser is opened. Code 0 means success/equal outputs, 1 means changed
outputs/membership/policy, and 2 means invalid evidence/input or execution failure.

## One place to register a report

`config/reports.toml` owns notebook source, input definitions, output contracts,
normal parameter defaults, and mode overrides:

```toml
[[reports]]
id = "my-report"
source = "notebooks/my_report.py"
# ...title, slug, inputs, figure descriptions and required artifacts...

[reports.parameters]
YEAR = 2025

[reports.modes.previous-year]
YEAR = 2024
```

Default mode is implicit. A new notebook plus its one report entry is automatically
included; there is no snapshot list, suite registry, adapter or CLI edit. Modes are
per report rather than the source's every-notebook × every-global-mode cross-product.
Only declared parameters can be overridden; reserved runner paths cannot be configured
as analytical parameters. Missing reports/modes and duplicate IDs fail before execution.

The notebook loads this same configuration. Papermill's literal parameter cell uses
`None` for optional analytical/input defaults; resolve them in the next setup cell
through the shared loader. Mode parameters and explicit execution values are injected,
so precedence is configured defaults → mode overrides → explicit values. Notebook
calculations, interpretation and report order remain notebook content.

Optional global comparison policy also lives here:

```toml
[snapshot]
png = "pixels"   # or bytes
tsv = "ordered" # or unordered, bytes
```

Use `tsv = "ordered"`, `"unordered"` or `"bytes"` alongside `png`; unknown keys fail.
The actual sample declares `png = "pixels"` and `tsv = "ordered"`. Ordered TSV
comparison parses fields but preserves column/row order; unordered comparison sorts
whole rows and retains duplicate multiplicity. Neither coerces numbers or applies a
tolerance. PNG pixel comparison ignores compression/metadata; byte policies are exact.
Policies are recorded with preserved configuration; changing them is a reported output
comparison difference. Current project settings do not redefine old captures.
DOCX compares canonical XML/rels, styles and media, excluding only ZIP packaging and
`docProps/core.xml`. Markdown and other artifacts compare bytes. Raw inventories remain
exact under every comparison policy; changing an archived file without its record
fails verification. These checks do not authenticate evidence against someone able to
replace all manifests and content, or establish analytical correctness.

## Stored evidence

Each report/mode lives at `<report-id>/<mode>/`, containing executed notebooks under
`notebooks/` and report artifacts under `exports/`. One shared preserved tree stores
executable source/config/lockfiles in `preserved/source/` and original input bytes in
`preserved/inputs/`, with paths relative to the project root. The root `manifest.json`
contains copied-runner records plus format `copied-runner-1`, selection, hashes and
comparison policy. Execution paths in notebook metadata may refer to deleted temporary
workspaces; retained inputs/source and relative artifact records are the reconstruction
surface. Original inputs are never overwritten.

Verification uses preserved registry definitions and validates source/input inventories,
notebook/artifact hashes, expected report/mode coverage, parameters, notebook errors,
execution counts and required artifacts. Runtime and input/source identity differences
are separate provenance results; they do not alone turn equal analytical outputs into
changed outputs. Source/config/lockfile copies permit dirty-source reconstruction.

The previous experimental capture layouts are not used or migrated. Existing evidence
is left alone. There is no compatibility machinery for them. Normal `poe execute`
outputs under `.runs/` remain a separate single-report execution bundle.

## Reviews and checks

The copied offline diff2html review groups changes by artifact and report/mode. Added
files preview candidate content, removed files preview baseline content, and changed
files preview both sides. Explicit labels and green/red/amber badges identify status.
Text previews use empty sides and `/dev/null` where appropriate; PNGs are embedded,
with absent sides labeled; DOCX previews show text and changed-part summaries. Provenance
is separate. There are no CDN assets; the bundled source JS/CSS are unchanged.

The base runner and snapshot adapter use a lock around capture/accept/repeat/cleanup.
Process death may leave `.operation-lock`; inspect before manually clearing it. No
automatic stale-lock deletion. Failed workspaces are retained and ignored by retention.
Retained complete snapshots are immutable by convention and verification; back them up.
Explicit external snapshot destinations are not retention candidates unless physically
inside `.snapshots/`. `latest`/`accepted` targets remain protected regardless.

Mutation checks live in `tests/test_snapshot.py`; source retention tests were copied
into `tests/test_snapshot_cleanup.py`. `poetry run poe check` runs unit checks and a
fresh synthetic single-report smoke without any accepted/private baseline. `check-full`
adds `snapshot repeat` and therefore requires an accepted snapshot. Real independent
snapshot captures and HTML rendering evidence are documented in VALIDATION.md.
