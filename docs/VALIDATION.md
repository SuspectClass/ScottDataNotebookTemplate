# Implementation validation

Local verification completed 2026-11-08 (America/Detroit).
Environment: macOS, Python 3.13.11, Poetry 2.5.1, Pandoc 3.11.

- `poetry check --lock`: passed; the project installs from its committed lockfile.
- `poetry run poe check`: passed: Ruff, MyPy (12 source files), 41 tests,
  tracked-file hygiene, and a fresh synthetic notebook execution/export.
  The explicit input-dependent integration test is excluded from this command;
  its execution path is already exercised with synthetic inputs by smoke/clone checks.
- `poetry run poe baseline-self-test`: passed; a substantive artifact mutation is detected.
- `poetry run pre-commit validate-config`: passed. Hook installation remains an
  explicit per-clone operation. No remote CI run or branch protection was configured.
- Imports from `/private/tmp` resolve through the installed package, without path patches.
- A separate renamed copy (`voting_example`, distribution `synthetic-voting-example`)
  installed in its own Poetry environment and passed `check` and comparator self-test.
- In that disposable synthetic copy, CLI capture/accept/repeat passed. A repeated
  run had equal analytical artifacts, including PNGs and canonical DOCX content.
  Changing the focus-election parameter returned status 1. Changing an input
  precinct returned status 1. Neither changed the accepted pointer. Recapturing
  an existing ID returned status 2. Alternate input/output paths containing spaces
  executed successfully and reproduced the accepted analytical outputs.
- The original input CSV bytes remained unchanged. No accepted baseline was selected
  in the main repository; explicit acceptance tests were confined to the disposable clone.
- Both chart PNGs were visually inspected: readable titles, axes, exact count labels,
  zero-based scales, and Unknown precinct retained. The saved executed notebook was
  rendered with nbconvert and inspected in a headless browser, including its report
  tables and rendered prose. Template-source prose remains visible in the notebook
  by design and is removed by the report exporter.
- Markdown/DOCX/media/TSV artifacts were produced. Export tests verify selected content,
  exclusion of internal cells/outputs, required artifacts, and semantic alt text links.
  The sample DOCX was checked for a single title and two embedded figures.

## Remaining visual and platform limitations

The native Word preview tool timed out. A usable bundled document page renderer
was not available in this environment. Consequently **DOCX page layout/pagination
has not been visually verified**; open `exports/sample/synthetic-voting.docx` in
Word before using it as a publication sample. Structural checks and successful
conversion do not substitute for this visual check. The HTML notebook preview is
not a claim of verified Word layout.

Linux CI is supplied but has not been run remotely; Windows and other Python minor
versions were not tested. Font/platform/tool changes may alter PNG or DOCX results.
The default comparator uses exact artifact equality and reports such changes rather
than silently normalizing them away.

The sandbox initially blocked dependency downloads and Jupyter loopback sockets;
those operations succeeded with approved escalation. Headless tests use Agg to
avoid macOS GUI-backend dependencies. Synthetic report kernels reject external
network requests while allowing local kernel communication.

## Local evidence

The ignored `.runs/acceptance/clone.log` and `clone-result.json` retain the exact
renamed-copy commands/results. The final main run is
`.runs/20261109T003610Z-c8ca40a738/`, with its executed notebook, source/input snapshots,
and manifest. `exports/sample/` contains a convenient copy of that report bundle.
These paths are local verification evidence, not committed runtime dependencies.

## Data and Methods Guide (2026-11-11)

Adapted the ordered notebook-section pattern from DeportationData commit
`9177c0417108ab84253dd44eb56896da8a3dc616`. A fresh offline synthetic run generated
separate report and companion guide Markdown/DOCX from the saved notebook.
Reviewed guide Markdown and DOCX XML: one title, one field-definition table,
resolved calculation values. Both TSVs and PNGs matched the previous saved sample
`.runs/20261109T003610Z-c8ca40a738` exactly; this sample is not an accepted baseline.
Main-report prose adds a guide reference; guide artifacts are intentional additions.
DOCX pagination/layout has not been visually verified. No accepted local baseline
was available for a baseline repeat. Focused tests exercise ordering, placeholder
errors, malformed/duplicate tags, missing/duplicate/unknown saved guide sections,
and separation from the main report.

Validation: Ruff/MyPy passed; 50 unit tests passed (one opt-in integration test
excluded); tracked-file hygiene and comparator self-test passed. The aggregate
`check` reached smoke but the sandbox denied kernel startup. Repeating `poetry run
poe smoke` with local loopback permission passed, including companion-guide value
and export-separation assertions (`.runs/20261111T215518Z-4429730f4c`).
