# Agent instructions for this data notebook project

Project: (project name).

## Project context

Describe this analysis in a few sentences: the question, its real input definitions and any
applicable plans. Keep the reusable rules below, and update project-specific examples that no
longer apply. See `docs/CLONING.md` for the adaptation checklist.

## Purpose and scope

Build analyses that someone else can rerun from preserved inputs, code, configuration, and a documented environment. Our inspiration is [Python for Reproducible Research — Collegica](https://www.collegica.org/python/reproducible-research/). Reproducing an answer does not prove that its definitions, assumptions, or interpretation are correct; check those separately.

These conventions apply throughout this repository. Keep project-specific setup, input contracts, and commands in README/configuration rather than introducing machine-specific assumptions here. Follow the user's current task scope and preserve unrelated work.

## Project guidance

- Keep report ID, parameters and required templates aligned across `config/reports.toml`, notebook source, helpers, test expectations, and docs. Name a figure or table only where the notebook renders it.
- Do not add a runtime dependency on sibling repositories or on the template. The exception is the CivicNotebookTools library, taken from its `main` branch in `pyproject.toml`, with `poetry.lock` recording the commit.
- Keep wording and design decisions (layout, captions, titles, prose) in the notebook, and reusable, unit-testable logic in libraries. Where practical, keep reusable logic general, so it could be contributed back to the template.

## Features from the template

- Template features are copied, not installed. `docs/FEATURES.md` lists each feature's ID, files, tests, config and dependencies, and how to adopt or update it. Follow it; do not copy files from memory. The template is read-only: never edit it in place.
- Copy first, customize after. First commit: a verbatim copy of the feature's files. Second commit: add a header to each copied file saying it was copied unchanged apart from that header, with the date and a GitHub link to the file at the template commit it came from (`<repository URL>/blob/<commit>/<path>`). Then customize it for this project (names, paths, settings, project-specific behavior) and add or adapt tests, as separate commits.
- Preserve the feature's interface (commands, flags, outputs, config keys) and its behavior under default configuration, and ask before changing either. Prefer configuration, a subclass or an adapter to editing a copied file, so the next update from the template stays simple.
- Every feature taken must end up kept or deliberately omitted with the owner's approval. Report gaps; never describe a partial copy as the whole feature, and do not drop features of a copied tool just to keep the project small.
- Get things working in this project first. Where practical, make improvements so they could be contributed back to the template: small, general, tested, and separate from project-specific changes. This is a should, not a must. To reuse code from another project, prefer contributing it to the template first (where it is copied and generalized) and taking it from there.
- Keep `docs/VENDORED_FEATURES.md`: for each template feature this project has taken, its ID, the template commit it came from, the date, and any local changes to its files. Create it when the first feature is taken. Update the row in the same commit that adopts or updates a feature.
- When asked to "update the X feature", follow the "When asked to \"update the X feature\"" steps in `docs/FEATURES.md`: diff the template since the recorded commit, apply it without discarding local changes, ask before interface changes, run the checks, and update the record. Do not update unrelated features in the same change.

## Start each task with context

- Read the README, relevant plans, `pyproject.toml`, report configuration, and any more specific agent instructions. Inspect Git status before editing; leave unrelated changes intact.
- Establish whether the task changes analytical behavior, presentation, or infrastructure. For refactors, preserve accepted results and wording. For intentional analytical changes, state which definitions or results are expected to change and verify them.
- Use existing helpers and documented tasks: `poetry run poe` lists every task, and `poetry run poe snapshot help` the baseline commands. Keep the dependency stack small; do not switch dependency managers, add a formatter, or broaden lint/type rules incidentally.

## Worktrees

### Setting up a worktree

Run these from the worktree's root before you commit or push from it. Each worktree needs its own environment: the commit and push hooks run `poetry run poe ...`. Without the worktree's own environment Poetry creates an empty one and the hook fails with "Command not found: poe"; with another checkout's environment activated, the checks use that one and can pass without testing this worktree's package.

1. `unset VIRTUAL_ENV`, so Poetry does not reuse another checkout's environment.
2. `poetry sync --with notebook,dev`
3. `poetry run poe check`

### Setting up a worktree for VS Code

When asked to set up your worktree for VS Code, do the first two setup steps above, then:

3. `poetry run poe vscode`
4. `poetry run poe check`
5. Run `poetry run poe materialize`. It creates the missing `.ipynb` files and keeps existing ones, which may hold unsaved work.

Then tell the user what is left to do in VS Code: install the extensions `poe vscode` printed, open the worktree folder, run "Python: Select Interpreter" with the path `poe vscode` printed, run "Developer: Reload Window", and pick the same interpreter as the notebook kernel.

### Removing a worktree

- Remove every worktree you create once you are done with it, using `poetry run poe worktree-remove NAME` from the main checkout, never a bare `git worktree remove`, which leaves its Poetry environment behind (README, "From a Git worktree"). It deletes git-ignored files, so first copy out anything worth keeping, such as `.snapshots/`. A locked worktree (Claude sessions lock theirs) must be unlocked first with `git worktree unlock PATH`.

## Preserve reproducibility

- Use the project's Poetry environment and committed lockfile. Run project tasks through `poetry run poe <task>` once available. Dependency updates must be deliberate, with corresponding lockfile and validation changes.
- Import reusable code from the installed package. Do not add notebook `sys.path` patches or make tests pass only through repository-root imports. Verify the kernel belongs to the project environment.
- Execute notebooks from beginning to end in fresh kernels. Do not depend on cell execution history, variables left from a prior run, unsaved outputs, or automatic module reloads.
- Resolve input roots, output roots, and report configuration explicitly. Keep derived parameters after Papermill's `parameters` cell; that cell contains independent literal defaults only and is the one place a default lives; `config/reports.toml` lists only a report's differences (a variant of a report is another report). Document override precedence.
- Keep execution offline by default against saved inputs. Separate fetching or refreshing external data from report execution. Never silently substitute current API responses or changed remote files for a historical snapshot.
- Keep original input bytes and reviewed supplementary inputs unchanged and available outside the run. Runs and snapshots read them in place and record their hashes. Read every input through `InputFiles` (`civic_notebook_tools.provenance.input_files`): the notebook is the one source of which files a run used, and a file read any other way is not in the manifest. Record how authorized users can obtain the exact snapshots; hashes alone cannot recover data.
- Record effective non-secret parameters, the Git revision, whether the working tree was clean (anything differing from HEAD: modified, staged or untracked non-ignored files) with the changed files, input and lockfile hashes, tool versions, and artifact inventory. Warn when a run starts from an unclean tree: its results cannot necessarily be reproduced from the revision alone.
- Make date windows, timezone, units, random seeds, and ordering rules explicit. State numeric tolerances and platform/rendering limitations. Do not promise byte-identical results across environments without evidence.

## Notebook authorship

- Track Jupytext percent-format `.py` notebook sources; treat `.ipynb` working copies as generated local files. Preserve cell boundaries, meaningful tags, and necessary metadata.
- Materialize automated runs directly from tracked source. For interactive edits, save and synchronize before switching representations. Never overwrite unsaved owner edits or resolve concurrent changes solely by choosing the newest timestamp.
- Structure the notebook as literate programming. Use a heading to introduce each report topic (numbered for report questions), and keep its prose, calculations, charts, tables, and display cells together under that heading. Place Data and Methods Guide cells beside the calculations and outputs they explain, even when those cells are assembled into a separate document. Place source descriptions immediately before the cells that load those inputs. Define shared input schemas once in the guide appendix, and refer to those definitions from the relevant sections. Put setup and calculations used by multiple sections in clearly labeled shared cells.
- Keep report-specific cohort choices, denominators, labels, exclusions, and interpretation visible in the notebook or explicit configuration. Extract reusable transformations and rendering into typed package helpers with documented input/output columns and grain.
- Validate required columns, types, identifiers, missingness, date coverage, uniqueness, join cardinality, and empty inputs as relevant. Distinguish absent data, zero observations, and unavailable analyses. Preserve leading-zero identifiers and make timezone boundaries deliberate.
- Do not edit wording the owner has written without their approval. For report prose, do not rephrase it or add hedging, qualifications, or new framing unless asked; when asked to put variables or placeholders into supplied wording, preserve the wording exactly and make only those substitutions. Do not mechanically replace locality names in conclusions whose supporting evidence is specific to the original study.

## Report and export boundary

- Mark notebook-only cells with `report_internal`. Keep dynamic prose in uniquely named `markdown-template:<name>` Markdown cells and render it where it belongs in the report. Missing values/tags, duplicate tags, and missing required rendered content must fail clearly.
- Keep supplemental calculation and table documentation beside its analysis in `data-guide:<name>` Markdown cells tagged `report_internal`; the guide follows notebook order, and a `guide-slot:<name>` cell places a section elsewhere. Render identified `guide` outputs after calculations and declare required sections/artifacts in report configuration. Export the companion Data and Methods Guide from the same run, retaining essential definitions and caveats in the main report.
- Build each chart in its report section and render it through the figure manager with a stable semantic name, such as `figman.render(fig, "monthly_events")`. Keep names, visible titles, and order stable unless the task changes them. Write the descriptive alt text in the notebook, beside the plot: `figman.render(fig, "monthly_events", alt_text="...")`. List the figure's file (`media/monthly_events.png`) in `required_artifacts`.
- Explicitly identify report Markdown, tables, and figure outputs using the package's display contract. Do not export arbitrary logs, DataFrame previews, QA output, code inputs, or template source cells. Test filtering; tags have no effect unless the exporter implements them.
- The notebook owns analysis and narrative order. Package helpers own generic document production; configuration or a thin adapter owns report filenames and special cases.
- Build reports only from a completed, validated run: every cell executed in order, no errors. An export from incomplete state must fail clearly or be explicitly marked partial, and stale output must never look complete. A report is written by the notebook's last cell from what the kernel displayed in this run (`InteractiveReport.write`), which refuses when a cell failed or did not run; it never reads the notebook's own partially saved outputs. The runner then checks the files exist and seals them.
- Keep Markdown as an inspectable intermediate and generate DOCX from that Markdown. Use relative media links, semantic filenames, and explicit required-artifact checks. Fail clearly for missing Pandoc or incomplete output.
- Write each report's outputs to its own output directory (`<output_root>/<report id>/`) with a manifest whose status (`complete`, `mixed`, `failed`) says whether the directory is one run's output. Preserve failure artifacts for diagnosis; stale files from an earlier run must never satisfy the current run's success checks or make a directory look complete. Never overwrite raw inputs.

## Baselines and validation

- Use `poetry run poe snapshot` for capture, verification, comparison, acceptance, repeat and cleanup (`snapshot help` for details). `latest` and `accepted` are links in the snapshot directory (`.snapshots/`, or `[snapshot] directory` in `config/reports.toml`). Register each report once there; do not maintain snapshot membership or notebook parameter defaults separately. Keep the copied `baseline_runner.py` recognizable and explain each patch; put project-specific behavior in `snapshot_adapter.py`.
- Cleanup keeps the newest `keep_newest` captures plus `latest` and `accepted`. `snapshot cleanup` previews and `--apply` deletes. `capture` and `repeat` delete with no `--apply` when `[snapshot.cleanup] enabled` is true (`--no-cleanup` skips it), never removing the new capture, the `--baseline` or a named path. Other subcommands never delete. `poe clean-exports` deletes report outputs instead.
- **Never move, accept or recapture over the owner's accepted baseline** (the snapshot tool's `accepted` link). The owner manages it by hand as their QA reference, and moving it makes their own repeat report "equal" against a baseline that already contains your changes. Run into a new, named directory and compare against the reference the owner names (`repeat --baseline BASELINE NEW_DIR`, or `capture NEW_DIR` then `compare BASELINE NEW_DIR`), and give them the exact command so they can run the same comparison.
- Baseline captures are immutable. Repeat runs create new candidates; they never overwrite or automatically accept a baseline. Acceptance is a separate explicit operation on a reviewed capture, within the user's authorized task scope.
- For refactors of an established report, identify its accepted baseline before editing and compare afterward. If there is none, or it predates the current outputs, remind the user to create or update it before the refactor begins; do not substitute weaker checks and then call the outputs unchanged.
- To check a change that should not alter the output, commit it and run `poetry run poe snapshot repeat` (`--report <id>` for one report). Report every difference from the accepted baseline, blank-line-only ones included, and ask before accepting. The capture includes uncommitted edits, so start from a clean tree, and it can delete older captures (see cleanup above; `--no-cleanup` keeps them). Skip it for changes that cannot affect the output, such as docs, tests and plans. While still writing, it is enough to run `poe execute --report <id> --output-root <new folder>` before and after a change and compare the two report folders with `poe compare-exports <before> <after>`.
- Compare the report content, tables, figures and every file the run wrote. Keep provenance differences distinct from analytical differences. Normalize only documented incidental variation; do not relax tolerances or exclusions to conceal a substantive regression.
- Avoid raw DOCX ZIP-byte comparison. Use the configured content/structure checks and inspect layout for material export changes. Markdown is the primary narrative review surface.
- Use focused unit tests for reusable logic and failure contracts, plus a snapshot comparison for execution/export. Keep private-data integration tests explicit. Do not duplicate a costly notebook run when an existing check already covers the same behavior.
- `check-static` means Ruff/MyPy; `check` adds unit tests and hygiene without private inputs or a local baseline; it does not run the reports. `check-full` adds the configured local baseline repeat. Inspect actual task definitions before invoking them.
- When you replace the example's data, validate your real input contract: update the checks to your required columns, types and expected counts, and run the project's documented checks against them.
- Report actual checks and results, skipped checks and why, expected output changes, and remaining limitations. Never describe successful execution alone as proof that outputs are unchanged.

## Data and repository hygiene

- Keep working files in `plans/`: plans, checklists, inventories, audits, scratch notes and drafts. It is git-ignored (or lives outside the repository, beside it) and discarded when the work is done. Tracked files must not link to `plans/`.
- Put only durable project documentation in `docs/`: contracts, design decisions and instructions that stay true as the code changes. Do not commit history lessons: how or when something was done, parity or validation logs, dated results, diffs against a source, or the reasons for past decisions. Those belong in the commit message or PR description. Before adding a doc, name who will read it and what they would do differently without it.
- Document each thing once, where its reader will look. Usage goes in the tool's `--help` plus a short README summary; contracts in `docs/DESIGN.md`; the reason for non-obvious code in a comment; feature file lists in `docs/FEATURES.md` once it exists. A new standalone document needs a reason none of those fit. Before discarding a plan, move any lasting fact to one of these places and drop the rest.
- When a PR gets review feedback, rewrite its branch history so the changes read as if they were made that way from the start: fold fixes into the commits they belong to, keep one logical change per commit (a verbatim copy stays its own first commit), and update the PR with `git push --force-with-lease`. Do not append "address review feedback" commits. Rewrite history only on a PR branch or on local commits that have not been pushed; never rewrite `main` or any other pushed branch, and say when you have rewritten a PR branch.
- Commit source, configuration, lockfiles, documentation, and explicitly safe synthetic fixtures. Keep private data, credentials, caches, executed notebooks, exports, run manifests, and local baselines out of Git by default.
- Ignore rules do not untrack existing files and do not protect sensitive literals in source. Inspect staged/tracked files when changing data or artifact paths. Avoid printing private records or secrets into logs and test artifacts.
- Keep hooks configured in version control and installation explicit per clone. Hooks delegate to project tasks; CI verifies safe synthetic checks independently. Do not bypass failing checks to finish a task.
- Archive or publish only when requested. `poe publications` can publish a run to a folder or Google Drive (README, "Publish and reproduce a run"); never push to a shared location, and never make a repository public for the reproduce line, without being asked. Git holds source and configuration, and version-specific Zenodo releases for suitable public artifacts are not built in. Nothing requires connecting these services.
