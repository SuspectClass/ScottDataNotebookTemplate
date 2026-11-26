# Local shared-library adaptations

These adaptations do **not** preserve full source-library behavior. See
[known differences from the sources](#known-differences-from-the-sources) below.

These helpers are local copies/adaptations, with no runtime dependency on sibling
repositories. Source inspection date: 2026-11-08. Keep fixes portable and consult
this inventory before copying another version back into a project.

| Template helper | Existing source | Retained and changed behavior |
| --- | --- | --- |
| `figures.FigureManager` | DeportationData `deportation/report_figures.py`, itself adapted from FlockData `flock/plots.py` | Retains per-run numbering, title discovery/prefix replacement, semantic names, PNG rendering, and closing figures. Adds duplicate-name validation, mandatory alt text, portable saved-output identity; exporter owns final file placement. Journey Sankey logic stays in its domain project. |
| `report_display.ReportDisplay` | FlockData `flock/report_display.py` | Retains per-run numbered captions and bounded interactive previews. Report tables use explicit semantic identity and portable Markdown/TSV rather than relying on Styler HTML. Previews remain notebook-only. |
| `report_templates` | DeportationData `deportation/report_templates.py` | Adapts exact-path tagged Markdown lookup and Python format-map rendering. Adds simple-placeholder restrictions and whole-notebook duplicate checks. |
| `report_export` | DeportationData `deportation/report_export.py`, `macomb_report_export.py`; FlockData `flock/report_export.py` | Adapts tag filtering, saved output selection, Markdown intermediate/media and Pandoc conversion. Removes report filenames and deferred-template MIME assumptions. Uses the versioned generic display contract. |
| `baseline_runner` / `snapshot_adapter` | DeportationData `deportation/baseline_runner.py` | Runner, diff2html assets and retention tests copied directly; a report-registry adapter supplies template details. See the copy provenance and patch notes below. The former rewritten baseline implementation has been removed. |

No voter, API, authentication, geography, redaction, or journey-selection code or
real data has been copied from NoviDems or the other reference projects. The CSV
fixtures were generated independently from the rules in examples/data/README.md.

## Companion guide adaptation (2026-11-11)

Based on DeportationData commit `9177c0417108ab84253dd44eb56896da8a3dc616`,
particularly `render_tagged_markdown_cells`, `write_macomb_data_guide`, and the
notebook's ordered guide sections. Retains documentation beside its calculations,
numeric section ordering, format-map interpolation, and companion Markdown/DOCX.
Uses restricted placeholders and configured section identities here; the notebook
emits saved guide payloads, and the post-execution exporter creates both documents.
No in-kernel document write or Macomb-specific schema/content is carried over.

## Copied snapshot implementation (2026-11-15)

`baseline_runner.py`, `assets/diff2html.min.js`, `assets/diff2html.min.css`, and the
retention tests originate from DeportationData. Exact source commit and original
file SHA-256 values are in [SNAPSHOT_SOURCE.json](SNAPSHOT_SOURCE.json).
[SNAPSHOT_RUNNER.patch](SNAPSHOT_RUNNER.patch) is the direct diff against that
source runner, making adaptations inspectable. The replaced implementation in
`baseline.py` and its tests have been removed rather than retained as a second engine.

The copied capture, verification, comparison, HTML-review, acceptance, pointer and
retention algorithms remain in the base runner. `SnapshotAdapter` supplies registry
entries, per-report modes, preserved inputs/source, exports, local kernel configuration
and supplementary evidence checks. All registry/default/mode data lives in the same
reports.toml used by notebooks; `baseline_suites` and separate membership lists are gone.

Runner patches:

- Hooks for per-mode notebook selection/required artifacts, parameters, environment,
  execution options, source/input preservation and metadata. These replace the
  hardcoded cross-product and `PYTHONPATH` injection; the copied loops remain.
- Retain failure workspaces and verify before publishing a complete capture. Source
  changes across report/mode executions fail. Cleanup has a validation hook and
  configurable keep count; dry-run is the default.
- Visible `latest`/`accepted` aliases. A separate small CLI implements the agreed
  command defaults and help, replacing the source's embedded CLI. Self-tests are
  tests, not public commands. Explicit destinations may live outside snapshot storage.
- Separate provenance differences from output equality; exclude evidence directories
  from output comparison. Source Git enumeration excludes snapshot/cache directories.
- Add/remove previews as well as changed previews, with absent-side handling,
  `/dev/null` text diffs, readable DOCX text/part summaries, explicit side labels,
  status colors and embedded PNGs. The original diff2html assets are unchanged.

Adapter differences from the source: exact stored evidence inventories/hashes;
verification against preserved registry; ordered TSV by default (source ignores row
order), optional unordered/raw-byte policies from `[snapshot]`; canonical DOCX
structure/style/media comparison (source treats DOCX as Markdown-derived). Decoded
PNG pixel comparison is inherited. Raw hashes always protect integrity. No source
private inputs, machine paths, domain selections or runtime sibling imports copied.

The normal single-report `runner.py` remains the existing automated execution helper;
it is separate from the copied snapshot manager. Both consume the same registry and
exporter. Its `.runs/` manifests are not snapshot-manager captures.

## Known differences from the sources

Reviewed 2026-11-15 against DeportationData `3ae62962` and FlockData `b1b1159`.
Existing source notebooks cannot be assumed to work unchanged with these helpers.

Not yet carried over:

- DeportationData `table_metadata.Column`/`Table`: published-column definitions,
  exact column/order validation, and documentation rendered from the same contract.
  Guide field definitions here are handwritten.
- DeportationData DOCX finishing: `cantSplit` table rows, Word Title style for
  the guide, and alt text in drawing properties instead of visible captions.
- DeportationData/FlockData deferred Markdown, which lets an early summary use
  values calculated later.
- FlockData `ReportDisplay.preview_table(..., name=...)`. Previews here are always
  notebook-only.
- FlockData `InteractiveReport` export from the live kernel. Export here requires a
  saved, completed notebook.
- HTML/Styler table conversion. Tables here use their own Markdown/TSV payload.

Deliberate differences:

- Template placeholders are simple names with format specifiers. The sources'
  attribute and index access (`{row.name}`, `{values[0]}`) is unsupported.
- `FigureManager` stores a 140-DPI PNG payload and writes files at export time. The
  sources write 180-DPI PNGs immediately.

The snapshot runner is being consolidated with FlockData's newer version; this
section will be updated when that work lands.
