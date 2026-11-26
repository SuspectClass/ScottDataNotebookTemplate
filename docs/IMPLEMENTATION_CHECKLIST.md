# Shared capability restoration checklist

Created 2026-11-15 from [the capability audit](SOURCE_CAPABILITY_AUDIT.md).
Order follows the user's priorities: baselines first, table metadata second,
display helpers and DOCX third. Completed boxes link to implementation evidence;
uncompleted phases remain a work plan. Phase 1 is implemented; see
[the baseline contract](BASELINES.md) and [validation evidence](VALIDATION.md).

Prefer adapting the working source helpers and their tests. Record source revision,
retained behavior, intentional differences, and compatibility limits in
LIBRARY_ORIGINS.md. Keep references read-only and retain the template's useful
provenance, isolation, explicit-output and artifact-integrity guarantees.

## 1. Baselines / snapshots — completed using copied source

The earlier implementation was replaced at the user's direction. Current behavior
and source diff are documented in [SNAPSHOTS.md](SNAPSHOTS.md),
[SNAPSHOT_SOURCE.json](SNAPSHOT_SOURCE.json), and
[SNAPSHOT_RUNNER.patch](SNAPSHOT_RUNNER.patch).

- [x] **1.1 Copy and provenance.** Copy the actual reference runner, diff2html assets
  and retention tests. Keep a direct patch and explain adaptations; remove the
  rewritten baseline engine. No migration/compatibility work requested.
- [x] **1.2 Verification.** Use the copied verification loop with adapter checks for
  preserved registry/source/inputs, report coverage, notebook/artifact integrity,
  parameters, execution state and required readable artifacts.
- [x] **1.3 Single registry.** Reports/defaults/modes live once in reports.toml.
  Default capture/repeat runs everything; --report/--mode narrows it. No suite list.
- [x] **1.4 Comparison.** Preserve copied comparator; retain separate provenance,
  decoded PNGs, configurable ordered/unordered/raw TSV, and DOCX structural checks.
- [x] **1.5 Tests.** Keep mutation/self-tests in tests/, using disposable captures;
  no public self-test command. Verify originals and accepted pointers are preserved.
- [x] **1.6 Reviews.** Copy offline diff viewer and extend previews to additions and
  removals, with labels, status colors, text/PNG/DOCX content and absent sides.
- [x] **1.7 Retention.** Copy retention algorithm, protecting visible accepted/latest
  aliases, validating complete evidence before deletion, with locks/dry-run default.
- [x] **1.8 CLI and evidence.** Expose snapshot capture/verify/compare/accept/repeat/
  cleanup/help with agreed defaults and optional capture/repeat destinations.
  Tests, fresh independent captures, rendered review and packaging checks are
  recorded in VALIDATION.md. No owner baseline is selected as part of testing.

## 2. Table metadata — one contract for exports and documentation

- [ ] **2.1 Port `Column`/`Table`.** Retain ordered registration, descriptions,
  derivations, duplicate rejection, exact names/order validation, validated CSV/TSV
  export, and documentation rendering. Adapt domain wording without reducing APIs.
- [ ] **2.2 Wire metadata into published tables.** Define metadata beside the sample
  table calculations and validate frames before display/export. Distinguish typed,
  full-precision calculation fields from renamed/rounded published fields. Document
  both where relevant; never infer a field's meaning from its name alone.
- [ ] **2.3 Generate guide sections.** Replace duplicated handwritten column lists
  with definitions and derivations rendered from the same table metadata. Keep
  report-specific cohort/denominator explanations visible in notebook sections.
  Include table name, grain, artifact path, units and rounding.
- [ ] **2.4 Prove drift fails.** Test undocumented, missing, duplicate and reordered
  columns; test escaping and metadata-generated guide content. Run the synthetic
  example and compare against phase 1 evidence. Review expected guide changes;
  accepted result values must remain unchanged unless explicitly intended.

Acceptance: changing a published column without its contract fails, and guide
field documentation is generated from the contract actually used for export.

## 3. Display helpers and DOCX — restore report production behavior

- [ ] **3.1 Named previews.** Restore `preview_table(..., name=...)` for deliberately
  published, numbered bounded previews and full-export notes. Unnamed previews stay
  notebook-only. Make full-table export and displayed subset unambiguous.
- [ ] **3.2 Styler/table compatibility.** Support intended HTML/Styler tables and
  captions through the saved-output contract. Carry over the source conversion
  behavior with escaping/missing-value tests. Do not admit arbitrary HTML/log output
  merely because it resembles a table; document unsupported styling.
- [ ] **3.3 Figure helper parity.** Restore supported immediate semantic PNG export
  and configurable DPI (including source 180 DPI behavior) while retaining saved
  payloads for authoritative post-execution export. Specify compatible constructor
  arguments and validate output destinations. Keep numbering, alt text, duplicate
  checks and figure closure. No writes to raw inputs or shared baseline directories.
- [ ] **3.4 Generic DOCX finishing.** Carry over `cantSplit` table-row properties,
  guide Title style without duplicate titles, and native drawing descriptions.
  Suppress unintended visible image captions while retaining accessible descriptions
  and the Markdown's descriptive alt text. Apply consistently to report and guide.
- [ ] **3.5 Structural and visual verification.** Test title styles, captions,
  drawing descriptions, table properties and relative media. Render/open both
  report and guide to inspect actual pagination, tables and figures. Record renderer
  and platform limitations; XML checks alone cannot close the layout requirement.
- [ ] **3.6 Baseline review.** Compare the full suite. Expected changes include guide
  documentation, document structure, intentional captions/styles and DPI; explain
  them individually. Table/calculation results must remain stable. Do not accept
  new baselines merely to make checks pass.

Acceptance: restored helpers work in a saved fresh-kernel example, previews do not
leak, intended tables retain captions, and both DOCX documents receive structural
and visual review.

## 4. Narrative/template compatibility — next after the requested three

These are reusable reporting features, unlike source-specific dataset logic.
They were previously restricted or deferred; implementing this phase requires
updating the older design plan's exclusions.

- [ ] **4.1 Deferred narrative placement.** Restore persisted deferred Markdown so
  a summary near the front can use calculations made later. Require unique slots,
  current-run values, and clear missing/duplicate failures. Preserve notebook
  narrative order; export from the saved completed notebook without live globals.
  Demonstrate the early-summary case in the synthetic example.
- [ ] **4.2 Formatting compatibility.** Inventory real source placeholder forms and
  restore supported attribute/index formatting with documented behavior, missing
  value checks and tests. Do not introduce expression evaluation. Keep strict
  identifier-only mode available if projects rely on that restriction.

Why fourth: these affect normal report authorship, but regression protection,
metadata correctness and document output should be established first.

## 5. Interactive workflow parity

- [ ] **5.1 Characterize current Flock interactive capture.** Inspect its modified
  working-tree implementation and tests; record a stable source snapshot for the
  adaptation. Do not assume uncommitted code is a validated reference release.
- [ ] **5.2 Restore current-run export convenience.** Capture current-kernel displays
  independently of autosave, reject failed/incomplete runs, and avoid stale outputs
  after reruns. Ensure capture hooks can be removed/restored safely. Materialize a
  complete saved artifact before invoking the same exporter used by automation.
- [ ] **5.3 Verify parity.** Interactive and automated runs of the same preserved
  inputs must yield equivalent declared report content. Cover reruns, exceptions,
  duplicate cell source and unsaved source edits explicitly.

Why fifth: useful for authors, but automated reproducibility must already work and
this source feature has uncommitted changes. Do not weaken the saved-artifact rule.

## 6. Compatibility closeout and release checks

- [ ] **6.1 Update the capability matrix.** Mark each audit row restored, deliberately
  different, or still open, with evidence and source revision. Revise the old plan,
  README, AGENTS, library origins and validation record to match actual behavior.
- [ ] **6.2 Capture migration boundaries.** Document/test compatibility for this
  template's existing captures. Importing DeportationData/Flock legacy layouts is
  optional work only if actual captures need it; never mutate originals in place.
- [ ] **6.3 Complete end-to-end acceptance.** Run documented checks, two independent
  offline synthetic suite runs, change-detection checks, and the clone/setup flow
  in a renamed copy. Preserve safe fixtures, lockfile and source/input provenance.
  Record unsupported Python/platform combinations and visual limitations honestly.

## Separate backlog — do not silently bundle into restoration

These were explicit scope exclusions, not substitutes for missing generic helpers.
Keep them visible; implement when the project needs them, with their own contracts.

- [ ] **Redaction and commentary modes:** highest priority in this backlog if a
  cloned project will publish sensitive records or needs audience-specific prose.
  The synthetic example does not establish safe private-data publishing behavior.
- [ ] **Archive/publish integrations:** Drive/Zenodo or another store, linked to
  preserved source/input/run identities; no publication until requested.
- [ ] **Data-fetch adapters:** explicit snapshot acquisition separated from offline
  execution; no runtime use of mutable APIs as a historical input substitute.
- [ ] **PDF output:** additional renderer, accessibility/layout checks and artifacts.
- [ ] **Domain table builders and specialized charts:** port for a concrete analysis,
  without importing private inputs or domain assumptions into generic infrastructure.
- [ ] **Released shared package/framework/generator, statistical stacks, stricter
  typing/schema tooling or formatter adoption:** separate decisions, not prerequisites
  for completing this checklist.

Reference-project mirror directories, machine paths, legacy output names and
private authentication/data are not behaviors to reproduce. Preserve useful
capabilities through project-neutral configuration instead.
