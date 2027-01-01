# Migrating from copied template files

For projects that copied files from this template, moving to the
[CivicNotebookTools](https://github.com/SuspectClass/CivicNotebookTools) library. **So far the `project`,
`provenance`, `authoring`, `commands`, `snapshot`, `storage`, `gdrive`, `reproduction`, `runner`,
`notebooks`, `devtools` and `export` modules exist.**

## 1. Add the dependency

```toml
dependencies = [
  "civic-notebook-tools[authoring,runner,snapshot] @ git+https://github.com/SuspectClass/CivicNotebookTools.git@main",
]
```

Name the library's `main` branch, not a commit. `poetry.lock` records the exact commit, so installs
repeat, and it moves only when you ask:

```sh
poetry update --lock civic-notebook-tools   # then `poetry sync`, naming your optional groups and extras
```

`poetry lock` alone keeps the locked commit. Commit `poetry.lock`, then run the checks and compare a
snapshot ([Check that the report is unchanged](#check-that-the-report-is-unchanged)).

To try library changes you have not committed, run `poetry run pip install -e ../CivicNotebookTools`.
The lock check then refuses runs, because the lock cannot say which library code ran: pass
`--no-lock-check`, do not publish those runs, and use `poetry sync` to go back. Name your optional
dependency groups, as in `poetry sync --with notebook,dev`, or `sync` removes them.

Leave out `runner` if you never read a notebook's parameter defaults, and `authoring` if you use
none of its modules, and `snapshot` if you take no snapshots. Then run `poetry lock` and
`poetry sync`, and delete `.mypy_cache/` (an old cache makes the library's types look like `Any`).

If your `AGENTS.md` forbids runtime dependencies on the template or a sibling repository, change
that rule to allow this one, as the template's `AGENTS.project.md` does.

## 2. Replace the copied files

| Copied file | Now |
| --- | --- |
| `config.py`: `Report`, `report_entries`, loading, parameters | `civic_notebook_tools.project.registry` |
| `config.py`: `safe_name`, `relative_path`, `location_path`, `expand_inputs` | `civic_notebook_tools.project.paths` |
| `config.py`: `shared_root`, `location_base` | `civic_notebook_tools.project.worktree` |
| `ignore_patterns.py` | `civic_notebook_tools.project.ignore_patterns` |
| `run_manifest.py`, `seal.py`, `input_files.py`, `input_sources.py`, `lockcheck.py`, `unredacted.py`, `git_provenance.py` | `civic_notebook_tools.provenance.<same name>` |
| `report_display.py`, `figures.py`, `report_templates.py`, `deferred_markdown.py`, `table_metadata.py` | `civic_notebook_tools.authoring.<same name>` |

| `report_export.py`, `data_methods_export.py` | `civic_notebook_tools.export.<same name>`; add the `export` extra |
| `interactive_report.py` | `civic_notebook_tools.export.interactive_report`. Keep a small module whose `InteractiveReport` subclass sets `registry_class`, as the template's does, so notebooks' imports still work. A project that replaced `export_notebook` overrides `export_documents` instead |
| `baseline_runner.py`, `snapshot_base.py`, `snapshot_cli.py`, `kernel.py`, `temporary.py`, `assets/` | `civic_notebook_tools.snapshot` (see step 5) |
| `storage/` except `gdrive.py` and `gdrive_google.py`, `link_download.py` | `civic_notebook_tools.storage` (see step 6) |
| `storage/gdrive.py`, `storage/gdrive_google.py` | `civic_notebook_tools.gdrive` (see step 6) |

Delete the copied files and their tests. Remove their rows from `docs/VENDORED_FEATURES.md`.

The loading functions are now methods:

| Before | After |
| --- | --- |
| `load_report(root, config, id)` | `ReportRegistry(root, config).report(id)` |
| `load_reports(root, config)` | `ReportRegistry(root, config).reports()` |
| `output_directory(root, report, out)` | `ReportRegistry(root).output_directory(report, out)` |
| `notebook_parameters(source)` | `ReportRegistry(root).notebook_parameters(source)` |
| `effective_parameters(root, report, overrides)` | `ReportRegistry(root).effective_parameters(report, overrides)` |

The least work is to keep your `config.py` as a small file that subclasses `ReportRegistry` and
keeps those function names, so callers do not change. The template's
`src/notebook_project/config.py` is an example.

Change the imports in your **notebooks** too, such as
`from civic_notebook_tools.authoring.figures import FigureManager`. Saved outputs keep the same
format, so notebooks do not need to be rerun for that.

The registry may be written either way: a `[reports.<id>]` table for each report, or the older
`[[reports]]` list, which the library keeps reading because saved snapshot captures use it. If a
report sets `guide_location`, your report class needs that field, as `TemplateReport` has; the
library's `Report` does not, and refuses a key it does not know.

## 3. Change imports in the files you still copy

`from .seal import ...` becomes `from civic_notebook_tools.provenance.seal import ...`, and so on
for each file in the table. Search tests too, including `monkeypatch.setattr("yourpackage.seal...")`
strings.

## 4. Sealing

`seal_exports(adapter, label, exports)` is now `Sealer().seal(Run(...), exports)`, so sealing no
longer knows about the snapshot adapter. In `snapshot_adapter.py`:

```python
from civic_notebook_tools.provenance.seal import Run, Sealer

class SnapshotAdapter(SnapshotBase):
    sealer_class = Sealer

    def seal(self, label, exports):
        report, parameters = self.members[label]
        run = Run(root=self.root, input_root=self.input_directory(report), report=report,
                  report_config=self.config, parameters=parameters, git=self.git_at_start(),
                  pandoc=self.external_version("pandoc", "--version"), check_lock=self.check_lock)
        return self.sealer_class().seal(run, exports)

    def finalize_exports(self, label, exports):
        self.sealed_inputs[label] = self.seal(label, exports)["inputs"]
```

The manifest has the same fields as before. A report with `input_sources` also needs that field on your report
class, as `TemplateReport` has, and your adapter checks and records the table around the seal; the template's
`finalize_exports` is the example.

## 5. Snapshots

Commands, options, help text and existing captures are unchanged. In `snapshot_adapter.py`, keep only what differs
from the library's adapter:

```python
from civic_notebook_tools.snapshot.adapter import RegistrySnapshotAdapter

class SnapshotAdapter(RegistrySnapshotAdapter):
    registry_class = Registry
```

Add `commands.py`, as the template's `src/notebook_project/commands.py`, and point the `snapshot` script at its
`snapshot` function. If you replaced the adapter by patching `snapshot_cli.SnapshotAdapter`, set `adapter_class`
instead. A project that names a report's files itself overrides `report_files_for`. Imports of `BaselineRunner` and
`unusable_tmpdir` come from `civic_notebook_tools.snapshot.runner` and `.temporary`.

`verify` and `compare` rebuild the adapter from your current code, with the config and lockfile the capture saved,
so existing captures need nothing. Run `poetry install` again so the `snapshot` script is rewritten.

## 6. Publishing

Commands, options, help text, config keys and what is published are unchanged. What your project keeps:

- **`publishing.py`**, as the template's: a `PublishingProject` subclass naming your `Registry`, your GitHub
  repository and the generator string `notebook_project.storage/1` (with your package's name if you changed it).
  The repository moves here from `storage/bootstrap.py`.
- **Google Drive:** `publishing.py` calls `gdrive.enable(PUBLISHING)` (from `civic_notebook_tools import gdrive`), and
  your package's `__init__.py` imports `publishing`: a command that never imports `gdrive` cannot open a Drive
  location. Keep the two Google libraries in your optional `storage` group.
- **`commands.py`**: add `PublicationCommands`, `DataCommands` and `GoogleDriveCommands`, and point the `publications`
  and `data` tasks at `python -m yourpackage.commands publications` (and `data`), `gdrive-login` at
  `python -m yourpackage.commands gdrive-login`, and `gdrive-token` at the same with `--print-token`.
- **`labels.py`**: re-export `civic_notebook_tools.commands.labels`; keep the file, which the hosted scripts look for.
- **`compare.py`, `reproduce.py` and `publish_cli.py`** go, with their tests. `publishing.py` gains `run_report`,
  which calls your runner's `execute` (give each updated-in-place location its `report`; a location without one is
  refused); `commands.py` adds a
  `ReproductionCommands` subclass with your snapshot adapter as `adapter_class`, given your `publications` and `data`
  groups; and the `compare-exports`, `reproduce`, `checkout-run`, `build-and-publish` and `reproduce-published` tasks
  run `python -m yourpackage.commands <name>`. A `main` that picks a group by name uses `COMMANDS.commands`, not
  `COMMANDS.groups`. Keep the task named `reproduce`: the hosted scripts run it. If you patched the adapter into
  these modules, set `adapter_class` instead.
- The notebook takes `reproduce_section` from `publishing`.

A project that changed the wording of `reproduce_section` in its copied `guide.py` writes that function in
`publishing.py`.

- **`cli.py` and `worktree_remove.py`** go, with their tests. `commands.py` adds a `NotebookCommands` subclass with
  your `Registry` as `registry_class`, and `DevToolCommands()`; the `materialize`, `sync`, `notebook`, `vscode`,
  `hygiene`, `versions` and `worktree-remove` tasks run `python -m yourpackage.commands <name>`; a `materialize`
  function in your `runner.py` goes too. Add the `notebooks` extra. `--project-root` now goes after the command.
  A `notebook-project` script can point at `yourpackage.commands:main`.

## Customizing

Subclass instead of editing. The library's `Report` has only `id`, `source`, `title`, `input_root`,
`parameters` and `output_root`. Add your own fields in a subclass, check them in `make_report`, and
check across reports in `check_reports`:

```python
@dataclass(frozen=True, kw_only=True)
class PageReport(Report):
    page: str

    @property
    def report_files(self):
        return [f"{self.page}.md"]

class Registry(ReportRegistry):
    report_class = PageReport

    def make_report(self, entry):
        report = super().make_report(entry)
        safe_name(report.page)
        return report
```

A report written as Markdown and Word files is the library's `export.report.DocumentReport`, with `slug`,
`required_templates` and `guide_sections`. The template's `TemplateReport`, in `src/notebook_project/config.py`,
adds `input_sources` and `guide_location`, and its `Registry` subclasses `DocumentReportRegistry`, which
has `check_slug`; override it to allow other report file names.

Add to the manifest, instead of rewriting it after sealing:

```python
class ProjectSealer(Sealer):
    def extra_fields(self, run, inputs):
        return {"input_sources": describe(run.input_root, inputs)}
```

and set `sealer_class = ProjectSealer`.

| To change | Override |
| --- | --- |
| Fields of a report, or the files it writes | subclass `Report`, set `report_class` |
| Where the registry comes from | `entries` |
| How an entry is read and checked | `make_report` |
| Checks across reports | `check_reports` |
| Entry keys to ignore | `unused_keys` |
| Reserved parameter names | `reserved_parameters` |
| Where a report's output goes | `output_directory` |
| How captions and tables are published | `ReportDisplay.markdown`, `.table`, `.numbered_caption` |
| How a figure is published | `FigureManager.publish` |
| Manifest fields, or files left out of it | `Sealer.extra_fields`, `Sealer.ignored_names` |

## Behavior changes

- **Operating-system files:** `.DS_Store` and `._*` files are never inputs or outputs. `Sealer.ignored_names`
  holds name patterns, so add yours to the library's `IGNORED` rather than replacing it.
- **Lock check:** a package the lock takes from Git must now be installed from the locked commit.
  A matching version number is no longer enough.
- **Error messages** name the library's modules.

## Check that the report is unchanged

Moving to the library should not change what your reports say. `poe check` compares no outputs, so
before you change anything, capture the current ones:

```bash
poetry run poe snapshot capture --no-cleanup   # note the directory it prints
```

After the migration, and each time you take newer library code, capture again and compare:

```bash
poetry run poe snapshot capture --no-cleanup
poetry run poe snapshot compare <the first directory> latest --open
```

Find the reason for every difference before accepting it.

## Running checks

`poe` uses a `.venv` in the project if there is one, even when another environment is active.
