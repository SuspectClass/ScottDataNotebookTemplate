# Agent instructions for this data notebook project

<!-- PROJECT CONTEXT: update this section when adapting the repository. -->
This repository demonstrates a reproducible analysis with entirely invented voting
participation data. The example compares participation across two elections and
synthetic precincts; it does not contain real voter data or vote choices. Its core
contracts are the roster and participation schemas in `examples/data/README.md`,
report IDs/parameters/artifacts in `config/reports.toml`, and the template design
and contracts in `docs/DESIGN.md`.
<!-- END PROJECT CONTEXT -->

When adapting this repository, replace the project context above with a concise
description of the new analysis, its real input definitions and applicable plans.
Keep the reusable instructions below and update any project-specific examples that
no longer apply. See `docs/CLONING.md` for the adaptation checklist.

## Purpose and scope

Build analyses that someone else can rerun from preserved inputs, code, configuration, and a documented environment. Our inspiration is [Python for Reproducible Research — Collegica](https://www.collegica.org/python/reproducible-research/). Reproducing an answer does not prove that its definitions, assumptions, or interpretation are correct; check those separately.

These conventions apply throughout this repository and projects cloned from it. Keep project-specific setup, input contracts, and commands in README/configuration rather than introducing machine-specific assumptions here. Follow the user's current task scope and preserve unrelated work.

## Project-specific implementation guidance

<!-- TEMPLATE MAINTAINERS: replace this section's project details after cloning. -->
- In the template repository, read `docs/DESIGN.md` before changing the scaffold. It defines the design decisions, contracts, and release acceptance test.
- Keep this example's data wholly synthetic. Its fixed roster assumes eligibility in both configured elections; participation means participation only. Retain leading-zero string IDs and the explicit Unknown precinct. An absent election is unknown coverage, not zero participation.
- Keep report ID, parameters, figure descriptions, tables, and required artifacts aligned across `config/reports.toml`, notebook source, helpers, smoke expectations, and docs.
- Do not add a runtime dependency on sibling repositories.
- Source projects are read-only. Import their code per the section below; private inputs, names, absolute paths, and domain assumptions must not survive generalization, but command syntax and features do.
- Keep the template small: no unrelated additions. A generator, separately released framework, remote storage integration, or migration of existing projects requires a concrete task. Small is not a reason to omit features of imported tools.
<!-- END TEMPLATE MAINTAINERS -->

## Importing from other projects

Importing a tool is **copy, then generalize**. Never reimplement it from a description or plan. Details: `docs/IMPORTING.md`.

- First commit: verbatim copy of the source, with its repository, commit and file paths in the commit message (reword an unpushed copy commit that lacks them). If the source is unavailable, stop and ask.
- Next: generalize (move project-specific names, paths, and hardcoded values into config or an adapter) and port plus add tests, as separate commits.
- Preserve the interface (commands, flags, outputs, config keys) and behavior under default config. Ask before changing either.
- Every source feature must end up kept, generalized, or omitted with owner approval. Report gaps; never describe a partial port as the same tool.

## Vendored template features

- Features from the template are copied, not installed. `docs/FEATURES.md` lists each feature's ID, files, tests, config and dependencies, and how to adopt or update it. Follow it; do not copy files from memory.
- Keep `docs/VENDORED_FEATURES.md`: for each template feature this project has taken, its ID, the template commit it came from, the date, and any local changes to its files. Create it when the first feature is taken. Update the row in the same commit that adopts or updates a feature.
- When asked to "update the X feature", follow the "When asked to \"update the X feature\"" steps in `docs/FEATURES.md`: diff the template since the recorded commit, apply it without discarding local changes, ask before interface changes, run the checks, and update the record. Do not update unrelated features in the same change.
- In the template repository, update `docs/FEATURES.md` in the same commit as any change that moves a feature's files, changes module imports, or adds, removes or changes the interface of a feature.

## Start each task with context

- Read the README, relevant plans, `pyproject.toml`, report configuration, and any more specific agent instructions. Inspect Git status before editing; leave unrelated changes intact.
- Establish whether the task changes analytical behavior, presentation, or infrastructure. For refactors, preserve accepted results and wording. For intentional analytical changes, state which definitions or results are expected to change and verify them.
- Use existing helpers and documented tasks: `poetry run poe` lists every task, and `poetry run poe snapshot help` the baseline commands. Keep the dependency stack small; do not switch dependency managers, add a formatter, or broaden lint/type rules incidentally.

## Preserve reproducibility

- Use the project's Poetry environment and committed lockfile. Run project tasks through `poetry run poe <task>` once available. Dependency updates must be deliberate, with corresponding lockfile and validation changes.
- Import reusable code from the installed package. Do not add notebook `sys.path` patches or make tests pass only through repository-root imports. Verify the kernel belongs to the project environment.
- Execute notebooks from beginning to end in fresh kernels. Do not depend on cell execution history, variables left from a prior run, unsaved outputs, or automatic module reloads.
- Resolve input roots, output roots, and report configuration explicitly. Keep derived parameters after Papermill's `parameters` cell; that cell contains independent literal defaults only. Document override precedence.
- Keep execution offline by default against saved inputs. Separate fetching or refreshing external data from report execution. Never silently substitute current API responses or changed remote files for a historical snapshot.
- Keep original input bytes and reviewed supplementary inputs unchanged and available outside the run. Runs and snapshots read them in place and record their hashes. Record how authorized users can obtain the exact snapshots; hashes alone cannot recover data.
- Record effective non-secret parameters, the Git revision, whether the working tree was clean (anything differing from HEAD: modified, staged or untracked non-ignored files) with the changed files, input and lockfile hashes, tool versions, and artifact inventory. Warn when a run starts from an unclean tree: its results cannot necessarily be reproduced from the revision alone.
- Make date windows, timezone, units, random seeds, and ordering rules explicit. State numeric tolerances and platform/rendering limitations. Do not promise byte-identical results across environments without evidence.

## Notebook authorship

- Track Jupytext percent-format `.py` notebook sources; treat `.ipynb` working copies as generated local files. Preserve cell boundaries, meaningful tags, and necessary metadata.
- Materialize automated runs directly from tracked source. For interactive edits, save and synchronize before switching representations. Never overwrite unsaved owner edits or resolve concurrent changes solely by choosing the newest timestamp.
- Put each numbered report question's Markdown heading before its analysis cells. Keep its calculations, interpretation, tables, and figures together. Put shared setup/calculations in clearly labeled internal sections.
- Keep report-specific cohort choices, denominators, labels, exclusions, and interpretation visible in the notebook or explicit configuration. Extract reusable transformations and rendering into typed package helpers with documented input/output columns and grain.
- Validate required columns, types, identifiers, missingness, date coverage, uniqueness, join cardinality, and empty inputs as relevant. Distinguish absent data, zero observations, and unavailable analyses. Preserve leading-zero identifiers and make timezone boundaries deliberate.
- Preserve user-authored report prose unless the requested task includes wording changes. Do not mechanically replace locality names in conclusions whose supporting evidence is specific to the original study.

## Report and export boundary

- Mark notebook-only cells with `report_internal`. Keep dynamic prose in uniquely named `markdown-template:<name>` Markdown cells and render it where it belongs in the report. Missing values/tags, duplicate tags, and missing required rendered content must fail clearly.
- Keep supplemental calculation and table documentation beside its analysis in `data-guide:<number>-<name>` Markdown cells tagged `report_internal`. Render identified `guide` outputs after calculations and declare required sections/artifacts in report configuration. Export the companion Data and Methods Guide from the same run, retaining essential definitions and caveats in the main report.
- Build each chart in its report section and render it through the figure manager with a stable semantic name, such as `figman.render(fig, "monthly_events")`. Keep names, visible titles, and order stable unless the task changes them. Supply descriptive alt text.
- Explicitly identify report Markdown, tables, and figure outputs using the package's display contract. Do not export arbitrary logs, DataFrame previews, QA output, code inputs, or template source cells. Test filtering; tags have no effect unless the exporter implements them.
- The notebook owns analysis and narrative order. Package helpers own generic document production; configuration or a thin adapter owns report filenames and special cases.
- Build reports only from a completed, validated run: every cell executed in order, no errors. An export from incomplete state must fail clearly or be explicitly marked partial, and stale output must never look complete. Do not treat an in-kernel final cell reading its own partially saved notebook as proof of a complete export.
- Keep Markdown as an inspectable intermediate and generate DOCX from that Markdown. Use relative media links, semantic filenames, and explicit required-artifact checks. Fail clearly for missing Pandoc or incomplete output.
- Write each report's outputs to its own output directory (`<output_root>/<report id>/`) with a manifest whose status (`complete`, `mixed`, `failed`) says whether the directory is one run's output. Preserve failure artifacts for diagnosis; stale files from an earlier run must never satisfy the current run's success checks or make a directory look complete. Never overwrite raw inputs.

## Baselines and validation

- Use `poetry run poe snapshot` for capture, verification, comparison, acceptance, repeat and cleanup. `latest` and `accepted` are visible links in `.snapshots/`. Register each report and its modes once in `config/reports.toml`; do not maintain snapshot membership or notebook parameter defaults separately. Keep the copied `baseline_runner.py` recognizable and explain each patch; put project configuration in `snapshot_adapter.py`. Cleanup is dry-run unless `--apply` or the project config enables automatic cleanup. Run `poetry run poe snapshot help` for details.
- Baseline captures are immutable. Repeat runs create new candidates; they never overwrite or automatically accept a baseline. Acceptance is a separate explicit operation on a reviewed capture, within the user's authorized task scope.
- For refactors of an established report, identify its accepted baseline before editing and compare afterward. If none exists, report that limitation and use the synthetic workflow and targeted checks; do not manufacture evidence of unchanged outputs.
- Compare declared report content, tables, figures, and required artifacts. Keep provenance differences distinct from analytical differences. Normalize only documented incidental variation; do not relax tolerances or exclusions to conceal a substantive regression.
- Avoid raw DOCX ZIP-byte comparison. Use the configured content/structure checks and inspect layout for material export changes. Markdown is the primary narrative review surface.
- Use focused unit tests for reusable logic and failure contracts, plus a fresh-kernel synthetic smoke run for execution/export. Keep private-data integration tests explicit. Do not duplicate a costly notebook run when an existing check already covers the same behavior.
- `check-static` means Ruff/MyPy; `check` adds unit tests and synthetic smoke without private inputs or a local baseline. `check-full` adds the configured local baseline repeat. Inspect actual task definitions before invoking them.
- For a new template release, rerun twice from preserved synthetic inputs in independent directories without network access, test comparator change detection, and verify a renamed copy works. For a cloned project, run its documented checks and validate the changed data contract. Test claimed Python/platform support rather than inferring it.
- Report actual checks and results, skipped checks and why, expected output changes, and remaining limitations. Never describe successful execution alone as proof that outputs are unchanged.

## Data and repository hygiene

- Keep working files in `plans/`: plans, checklists, inventories, audits, scratch notes and drafts. It is git-ignored (or lives outside the repository, beside it) and discarded when the work is done. Tracked files must not link to `plans/`.
- Put only durable project documentation in `docs/`: contracts, design decisions and instructions that stay true as the code changes. Do not commit history lessons: how or when something was done, parity or validation logs, dated results, diffs against a source, or the reasons for past decisions. Those belong in the commit message or PR description. Before adding a doc, name who will read it and what they would do differently without it.
- Document each thing once, where its reader will look. Usage goes in the tool's `--help` plus a short README summary; contracts in `docs/DESIGN.md`; the reason for non-obvious code in a comment; feature file lists in `docs/FEATURES.md` once it exists. A new standalone document needs a reason none of those fit. Before discarding a plan, move any lasting fact to one of these places and drop the rest.
- When a PR gets review feedback, rewrite its branch history so the changes read as if they were made that way from the start: fold fixes into the commits they belong to, keep one logical change per commit (a verbatim copy stays its own first commit), and update the PR with `git push --force-with-lease`. Do not append "address review feedback" commits. Rewrite history only on a PR branch or on local commits that have not been pushed; never rewrite `main` or any other pushed branch, and say when you have rewritten a PR branch.
- Commit source, configuration, lockfiles, documentation, and explicitly safe synthetic fixtures. Keep private data, credentials, caches, executed notebooks, exports, run manifests, and local baselines out of Git by default.
- Ignore rules do not untrack existing files and do not protect sensitive literals in source. Inspect staged/tracked files when changing data or artifact paths. Avoid printing private records or secrets into logs and test artifacts.
- Keep hooks configured in version control and installation explicit per clone. Hooks delegate to project tasks; CI verifies safe synthetic checks independently. Do not bypass failing checks to finish a task.
- Archive or publish only when requested. A documented optional recipe may use Drive for private/working snapshots, Git for source/configuration, and version-specific Zenodo releases for suitable public artifacts. Template implementation does not require connecting these services.
