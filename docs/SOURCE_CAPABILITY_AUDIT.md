# Source capability audit

Reviewed 2026-11-15. This corrects the earlier implication that the shared
libraries had been carried over with their useful behavior intact. They were
partly rewritten, and the previous origins notes did not enumerate the losses.
This audit records the original gaps. **Update 2026-11-15:** baseline phase 1
has since been implemented; see [the baseline contract](BASELINES.md) and
[validation record](VALIDATION.md). Other capability gaps remain open.

## Current implementation update

The later rewritten baseline engine has now also been removed. The reference
BaselineRunner, review assets and retention tests were copied directly; targeted
hooks and a registry adapter implement the agreed snapshot commands. See
SNAPSHOTS.md and SNAPSHOT_RUNNER.patch for current behavior and the exact source
diff. Baseline descriptions below are historical audit evidence. Table metadata,
display-helper and DOCX formatting phases remain open.

## Evidence and scope

Compared the template's current package, notebook, configuration, and design plan
with these reference files:

- DeportationData `deportation/table_metadata.py`, `report_templates.py`,
  `report_figures.py`, `report_export.py`, `macomb_report_export.py`,
  `baseline_runner.py`, and `baseline_adapter.py`.
- FlockData `flock/report_display.py`, `report_export.py`, and baseline runner
  interfaces. Flock's exporter currently has uncommitted changes; its interactive
  capture feature below is a current-source difference, not evidence that the
  feature existed when the template was first implemented.
- The requested DeportationData guide commit
  `9177c0417108ab84253dd44eb56896da8a3dc616`, including its DOCX finishing behavior.

Reference HEADs at inspection: DeportationData
`3ae62962e9c9cc3c51b85266482304a3371850e5`; FlockData
`b1b1159480032aa96aefd85b710f9e8c5bb97eb9`. These are source-package snapshots,
not a claim of whole-repository feature parity. References were read only.
No new tests or notebook runs were performed for this documentation audit.

## Omitted or reduced shared capabilities

| Source capability | Template implementation | Consequence and disposition |
| --- | --- | --- |
| `table_metadata.Column` and `Table`: ordered published-column definitions, derivations, duplicate checks, exact column/order validation, validated CSV/TSV export, documentation rendering | No equivalent metadata model. `report_display.table` serializes the supplied frame. Guide field definitions and derivations are handwritten. | Real omission. Data columns and documentation can drift independently. Restore the shared helper and use it for both table validation and generated guide documentation. This helper predates template implementation (source history records it on 2026-10-26). |
| Guide commit's `_finish_macomb_docx`: mark table rows `cantSplit` | No DOCX finishing pass | Real omission from the specifically requested pattern. Word may split a table row across pages. Restore as a generic document-production behavior with structural tests and layout review. |
| Same guide writer: Word Title style through Pandoc title metadata, removing the Markdown title from the conversion input | Ordinary H1 conversion only | Formatting parity was not retained. A single title was verified, but that does not establish the source's Title-style behavior. Restore deliberately while preventing duplicated titles. |
| Macomb report export: remove visible image captions for DOCX while assigning accessible descriptions to drawing properties | Template passes descriptive Markdown image links directly to Pandoc; no equivalent XML finishing step | Behavior differs. Descriptive image text may become visible captions alongside numbered chart titles. Native DOCX drawing descriptions/caption behavior have not been established equivalent by this audit. Port the source behavior and test the resulting XML and visible document. |
| `BaselineRunner.verify`: independently reopen captures, check recorded notebook parameters/errors, run modes, and required exports | Runner validates during creation; `accepted()` checks accepted artifact hashes; `compare()` checks completion manifests and report files | Partial replacement, not parity. There is no standalone verify command and no equivalent full revalidation of stored executed notebooks/parameters during review. |
| Baseline captures containing several notebooks and configured run modes | Each execution/capture targets one report ID with parameter overrides | A capture cannot represent an atomic suite of notebooks/modes. Separate report runs do not provide the source's suite-level guarantee. Not explicitly called out in the origins notes. |
| Baseline cleanup with dry-run and protection of accepted/latest captures | No cleanup command | Missing operational capability; local run directories accumulate. Restore only with explicit protection of accepted captures and safe deletion tests. This audit deletes nothing. |
| Rich HTML review: grouped changes, diff presentation/assets, previews across modes | Unified text diffs and embedded before/after PNGs | Basic review survives; richer navigation/presentation does not. Do not describe it as equivalent to the original review UI. |
| Source comparator: decoded PNG pixels; TSV comparison ignoring row order | Exact PNG and TSV bytes | Changed semantics, not merely smaller code. Template README/plan explicitly document exact comparisons and meaningful ordering. Do not silently adopt row-order normalization; expose/document any required comparison policy. |
| Flock `ReportDisplay.preview_table(..., name=...)`: named bounded preview can become a numbered report table with a full-export note | Template previews are always notebook-only; no `name` argument | Lost generic display capability. Keep exclusion as the default but support explicit intended report previews if preserving this API. |
| HTML/Styler table conversion and captions in shared exporters | Template produces its own Markdown tables through its saved MIME contract | A replacement for the sample, not compatibility with existing Styler-based notebooks. Existing helpers/notebooks cannot be assumed to work unchanged. |
| FigureManager writes semantic PNGs immediately to an export directory; source uses 180 DPI | Template stores a 140-DPI PNG payload and writes the file only during saved-notebook export | Deliberate architecture change with observable API, timing, and image-resolution differences. The numbering/name/close behavior was retained, not the full helper interface. |
| Unrestricted source `format_map` placeholders, including attribute/index access | Identifier-only placeholders | Deliberate documented restriction. Existing source templates using richer formatting need adaptation. |
| Baseline self-test mutates a copy of a real capture | Template self-test uses a tiny temporary fabricated report | Core change detection is exercised, but the self-test does not validate the actual project's complete capture/comparator path. Earlier disposable-clone checks provide separate evidence, not an equivalent self-test command. |

## Explicit plan exclusions and source-specific differences

These explain scope, but do not substitute for disclosing it to the user.

- Deferred narrative/summary placement: source has deferred Markdown resolution;
  plan section 5 and section 9 explicitly defer it. The template cannot place an
  early summary using later calculations through the source mechanism.
- Redaction, commentary modes, live API adapters, remote storage, PDF output,
  statistical/modeling stacks, framework/generator work: explicitly deferred or
  excluded in the plan. These should not be presented as implemented.
- Source legacy-capture migration and mirrored sibling-directory layouts are not
  retained. The plan deliberately chose a new run layout and preserved input
  copies. Domain-specific paths, journey logic, authentication, and private inputs
  are inappropriate to copy into the synthetic example.
- Current Flock `InteractiveReport` captures current-kernel displays independently
  of autosave. The template requires a saved, completed notebook for export and
  has no such helper. This is a current-source gap; timing of introduction has not
  been established here, and the source file is modified locally.
- Drive/publishing workflows and domain table builders were not implemented.
  This audit does not treat every source-package module as required template scope.

## Retained capabilities

Poetry/lockfile/Poe, Ruff/MyPy, unit/synthetic checks, hooks and CI configuration,
Jupytext sources, fresh Papermill execution, tagged narrative rendering, semantic
numbered figures, intended-output filtering, saved-notebook Markdown/DOCX export,
isolated run directories, source/input copies and hashes, manifests, immutable
capture IDs, explicit acceptance, candidate repeat, artifact comparison, and basic
HTML review exist. Their presence is not proof of API or behavior parity.

The template also adds useful behavior: a project-local kernel, external-network
socket guard, copied input snapshots, source-change detection, accepted artifact
hash checks, and canonical DOCX structure comparison. Those additions do not
compensate for undisclosed omissions.

## Baseline restoration status (2026-11-15)

Independent verification, atomic multi-notebook/mode suites, guarded retention,
grouped offline review and real-capture self-tests are now implemented. Comparison
policies are persisted: decoded RGBA PNGs, ordered TSV by default, explicit unordered
TSV, raw-byte alternatives, and retained canonical DOCX comparison. Schema-1
captures are rejected explicitly without modification. No legacy source-project
capture importer was added. See BASELINES.md for the exact contract and differences.
The baseline rows above describe the pre-restoration state, not current status.

## Prioritized restoration work

The user's 2026-11-15 priorities supersede the initial correction order:
1. Baselines.
2. Table metadata.
3. Display helpers and DOCX formatting.

See the [implementation checklist](IMPLEMENTATION_CHECKLIST.md) for individual
work items, acceptance criteria, remaining compatibility features and the separate
optional backlog. This audit remains evidence of gaps, not implementation status.
