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

## Baseline restoration, phase 1 (2026-11-15)

Covers the rewritten baseline engine: schema 2, verification, suites,
policies, capture-based self-tests, offline review, and safe retention. That engine
was later replaced by the copied runner (next section).

- `poetry run poe check`: passed with approved local Jupyter loopback access:
  Ruff/MyPy, **85 unit tests**, tracked-file hygiene, fresh synthetic execution,
  export and standalone evidence verification. One opt-in private-input integration
  test remains excluded; real synthetic multi-notebook execution was tested below.
  Smoke evidence: `.runs/20261115T063825Z-0816e3dec3/`.
- After the final review-only HTML styling/heading adjustment, `check-static` and
  all 85 unit tests passed again. No analytical code changed in that adjustment.
- `poetry check --lock` and `git diff --check`: passed; no new dependencies or lock
  updates were needed.
- `poetry run poe baseline-self-test` passed using the existing verified smoke run,
  without executing another notebook. Explicit-path self-test passed too.
- Independent disposable project `/private/tmp/template-baseline-phase1-u6xnzv7j`
  exercised capture, explicit acceptance, inferred-suite repeat and verification
  of **two notebook sources / three report-mode members**. All six fresh offline
  kernels succeeded; the two suites had equal outputs and provenance. Its self-test
  detected narrative/table/figure/document changes in every member and missing
  artifacts for each member. Accepted pointer and all accepted files remained
  unchanged. `acceptance-results.json` there records the results; the reproducible
  local driver is `/private/tmp/verify_template_baselines.py`.
- Probed the actual source `BaselineRunner._artifact_value` against those artifacts:
  both comparators ignore PNG metadata; source TSV ordering matches the template's
  explicit unordered mode while the template default detects reordering; template
  DOCX structure checks detect changes the source's presence-only policy ignores.
- Unit tests cover notebook/parameter/source/input/artifact corruption, partial
  suites, missing/duplicate/unknown members, policy changes, TSV columns and duplicate
  multiplicity, PNG pixels/metadata, DOCX styles/ZIP metadata, escaped HTML review,
  CLI statuses, lock/symlink rejection and retention. Deletion tests used disposable
  fixtures only. Schema-1/future manifests fail without being rewritten.
- Generated a four-change review from a disposable real suite and inspected it in
  headless Chrome. It had four navigable artifact sections, two loaded embedded PNGs,
  no broken navigation links, no scripts/external resources, and no horizontal page
  overflow at 1400×950. Example: the disposable project's `changed-review/review.html`.

No accepted baseline was created or changed in this repository. Acceptance was
confined to the disposable project. Older schema-1 local samples remain intact and
are not valid schema-2 baseline inputs. DOCX page-layout limitations from the earlier
record remain; this phase changes baseline infrastructure, not document formatting.
Linux CI was not run remotely; verification was on the documented macOS/Python 3.13
environment. Snapshot verification is internal integrity checking, not authentication
against an actor able to rewrite all evidence and pointers.

All eight analytical artifacts from the earlier saved guide sample
`.runs/20261111T215518Z-4429730f4c/report/` matched the phase-1 smoke report under
the documented comparison rules. This is a direct saved-artifact check, not a
comparison against an accepted baseline (none exists in the main repository).

### Default selection corrected (2026-11-15)

Capture and repeat now default to generated suite `all`: every report's default
mode plus every named-suite mode, deduplicated by report/mode. Explicit `--report`
and `--suite` narrow the run. Newly added reports/modes are included rather than
inheriting a narrower accepted selection. Conflicting mode definitions/policies
fail clearly. This matches the source runner's all-notebooks/all-modes default.

Ruff/MyPy and **89 unit tests** passed (one opt-in integration test excluded).
A no-selector capture in disposable project `/private/tmp/baseline-default-all-09ui7eyc`
executed both sample modes and passed suite verification. No main-repository
baseline was accepted. Existing named schema-2 captures remain verifiable; their
preserved definitions are not changed by the new default.

## Copied runner, shared registry and snapshot CLI (2026-11-15)

The rewritten baseline engine was removed. The actual DeportationData runner,
diff2html assets and retention tests were copied; SNAPSHOT_SOURCE.json records the
original revision/hashes and SNAPSHOT_RUNNER.patch records the direct changes.
Reports, defaults and modes now have one registry in config/reports.toml. The
snapshot CLI implements visible latest/accepted aliases and the agreed defaults.
Added/removed text, PNG and DOCX artifacts receive labeled, colored previews.

- Final `poetry run poe check` passed: Ruff/MyPy (14 files), **68 tests**, hygiene
  and fresh offline synthetic smoke (`.runs/20261115T174808Z-b9c1f7f43c`). One
  opt-in private-input integration test was excluded. Tests for the removed engine's
  old schema/suite APIs were replaced with copied retention and adapter/CLI tests.
- Two independent copied-runner captures executed both sample modes (four fresh
  kernels) in `/private/tmp/copied-snapshot-acceptance-3jp5snmz`. Default verify,
  accept, optional-path repeat and default compare succeeded; outputs matched and
  the accepted snapshot and pointer stayed unchanged. Local driver:
  `/private/tmp/test_copied_snapshots.py`; results: acceptance-results.json there.
- Headless Chrome review inspection: six added/removed cards covering text, PNG
  and DOCX, explicit side labels, distinct green/red badges, two loaded embedded
  PNGs, no external resources and no horizontal overflow at 1400x1000. Review:
  that disposable project's addition-removal-review.html.
- `poetry check --lock`, wheel build and `git diff --check` passed. Wheel inspection
  confirmed the snapshot console entry point and both copied viewer assets.
- All eight earlier sample report/guide/table/figure artifacts matched the final
  smoke under the declared comparison rules. No owner snapshot was accepted or
  modified in the main repository; test acceptance used disposable projects only.

No remote CI or additional platforms were tested. Existing DOCX page-layout limits
remain; this work changes comparison previews, not document formatting. Snapshot
migration/compatibility was intentionally not implemented, as requested.

## Unpinned Python version (2026-11-26)

`requires-python` is now `>=3.11` (the `tomllib` minimum) instead of 3.13 only;
setup, CI and MyPy use the default `python3`. Relocking kept every existing package
version and added alternatives needed only below 3.13. On macOS with Python 3.14.7
and Poetry 2.5.1, `poetry check --lock` and `poetry run poe check` passed: Ruff/MyPy,
68 unit tests (one opt-in integration test excluded), hygiene and fresh synthetic
smoke (`.runs/20261126T051105Z-5704cf2f28`). Its report, guide, both TSVs and both
PNGs are byte-identical to the Python 3.13 run `.runs/20261115T174808Z-b9c1f7f43c`.
Python 3.11–3.13 were not tested after this change, and CI has not run remotely.
