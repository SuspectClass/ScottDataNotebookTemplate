"""Adapter that binds the shared snapshot behavior to this project's report registry."""
from pathlib import Path
import json
import os
import tomllib

from .config import effective_parameters, load_reports, location_base, relative_path, shared_root
from civic_notebook_tools.provenance import input_sources
from civic_notebook_tools.provenance.git_provenance import git_state as read_git_state, warn_if_unclean
from civic_notebook_tools.provenance.run_manifest import read_manifest
from civic_notebook_tools.provenance.seal import Run, Sealer
from .snapshot_base import SnapshotBase, check_report_ids, parse_snapshot_settings, saved_selection, snapshot_directory, snapshot_timeout


class SnapshotAdapter(SnapshotBase):
    input_override: Path | None = None  # a parallel input tree, set by configure_input_dir
    sealed_inputs: dict  # label -> the inputs its sealed manifest recorded (set per instance)
    check_lock = True  # a run refuses to seal unless the installed packages match poetry.lock
    _run_git = None  # the Git state a single run started from (see git_at_start)
    sealer_class = Sealer  # writes each run's manifest

    def __init__(self, root: Path, config="config/reports.toml", report=None, *, read_defaults=True):
        self.root = root.resolve()
        self.config = str(relative_path(config))
        self.selected_report = report
        with (self.root / self.config).open("rb") as stream:
            settings = tomllib.load(stream).get("snapshot", {})
        self.comparison_policy, self.cleanup_enabled, self.cleanup_keep = parse_snapshot_settings(settings)
        self.snapshot_dir = snapshot_directory(settings)
        self.timeout = snapshot_timeout(settings)
        reports = load_reports(self.root, self.config)
        check_report_ids(r.id for r in reports)
        if report is not None:
            reports = [r for r in reports if r.id == report]
            if not reports:
                raise ValueError(f"Unknown report: {report}")
        self.reports = reports
        self.sealed_inputs = {}
        self.members = {}
        for r in reports:
            # One run per report. The label's "default" is the shared snapshot code's name for a run.
            self.members[f"{r.id}/default"] = (r, effective_parameters(self.root, r) if read_defaults else dict(r.parameters))

    @property
    def baseline_root(self):
        # Normalized, not resolved: "../snapshots" stays a sibling of the project (of the main
        # checkout, in a worktree; the default ".snapshots" stays in the worktree).
        return Path(os.path.normpath(location_base(self.root, self.snapshot_dir) / self.snapshot_dir))

    def configure_input_dir(self, path):
        """Read the inputs from `path` instead of the report's input_root."""
        self.input_override = Path(path).expanduser().resolve()

    def input_directory(self, report):
        if self.input_override:
            return self.input_override
        # Normalized, not resolved: "../data" stays a sibling of the project.
        return Path(os.path.normpath(location_base(self.root, report.input_root) / report.input_root))

    @property
    def base_dir(self):
        """Input names are recorded relative to the nearest directory containing the
        project and every input root (the project's parent for ../data). In a worktree whose inputs
        are shared with the main checkout, the main checkout stands in for the project, so the names
        match those recorded from the main checkout."""
        inputs = [self.input_directory(r) for r in self.reports]
        anchor = shared_root(self.root) if any(location_base(self.root, r.input_root) != self.root for r in self.reports) else self.root
        return Path(os.path.commonpath([anchor, *inputs]))

    @property
    def source_inputs(self):
        # Only the notebook knows what it reads, and it says so as it runs (see input_hashes), so a
        # capture has nothing to check or hash before the first run.
        return []

    def input_hashes(self):
        """The inputs the capture's runs read, as the notebooks recorded them, named from `base_dir`.

        Each run's own manifest holds what that run read. If a file changed between runs, this
        keeps the hash the first run saw, which is the state the capture started from.
        """
        names: dict[str, str] = {}
        for label, recorded in self.sealed_inputs.items():  # in the order the runs ran
            directory = self.input_directory(self.members[label][0])
            for name, digest in recorded.items():
                names.setdefault(str((directory / name).relative_to(self.base_dir)), digest)
        return dict(sorted(names.items()))

    def notebook_parameters(self, label, notebook_path, mirror):
        r, params = self.members[label]
        return {**params, "PROJECT_ROOT": str(self.root),
                "INPUT_ROOT": str(self.input_directory(r).resolve()),
                "OUTPUT_ROOT": str(self.exports_directory(mirror)),
                "TEMPLATE_NOTEBOOK_PATH": str(notebook_path), "REPORT_CONFIG": self.config, "REPORT_ID": r.id,
                "AUTOMATED_RUN": True}

    def saved_adapter(self, saved_root, data):
        # A capture keeps the registry but no code, and the notebooks hold the parameters' defaults.
        # So verification expects only what the registry itself sets; each run's manifest and the
        # executed notebook record the full parameters it used.
        return type(self)(saved_root, data["config"], read_defaults=False, **saved_selection(data))

    def export_report(self, executed, mirror):
        """The notebook writes its own report (its last cell calls ``session.write``); check that it did.

        The report's contents were already checked as they were written, so this only catches a
        notebook that ended without writing it, or wrote something other than the registry declares.
        """
        report = next(r for r in self.reports if f"{r.id}.ipynb" == executed.name)
        exports = self.exports_directory(mirror)
        absent = [name for name in report.report_files
                  if not (exports / relative_path(name)).is_file() or not (exports / relative_path(name)).stat().st_size]
        if absent:
            raise RuntimeError(f"{report.id}: the notebook did not write the report ({', '.join(absent)} missing or empty). "
                               "End the notebook with session.write(report, OUTPUT_ROOT).")


    def git_at_start(self):
        """The Git state the run started from, read once and reused (a seal must not re-read it).

        A capture reads it when it begins (begin_capture, which also warns about an unclean tree).
        A single run reads it the first time it is asked, at its start, and warns once there.
        """
        started = getattr(self, "_started", None)
        if started and "git" in started:
            return started["git"]
        if self._run_git is None:
            self._run_git = read_git_state(self.root, skip=self.skip_git)
            warn_if_unclean(self._run_git, "run")
        return self._run_git

    def seal(self, label, exports):
        """Write the manifest of the run `label` into its exports, and return it."""
        report, parameters = self.members[label]
        run = Run(root=self.root, input_root=self.input_directory(report), report=report, report_config=self.config,
                  parameters=parameters, git=self.git_at_start(),
                  pandoc=self.external_version("pandoc", "--version"), check_lock=self.check_lock)
        return self.sealer_class().seal(run, exports)

    def finalize_exports(self, label, exports):
        # Every run ends with its exports sealed: a manifest of what is in them and what made
        # them. A capture's per-report folder is then a sealed run folder too.
        report = self.members[label][0]
        rows = []
        if report.input_sources:  # checked before the seal, so that a bad row stops the run
            table = relative_path(report.input_sources).as_posix()
            input_root = self.input_directory(report).resolve()
            recorded = (read_manifest(exports) or {}).get("inputs")
            rows = input_sources.describe(input_root, recorded, table) if recorded else []
            if rows:
                input_sources.record_table_as_input(exports, input_root, table)
        self.sealed_inputs[label] = self.seal(label, exports)["inputs"]
        if rows:
            input_sources.record(exports, rows)

    def _artifact_value(self, path):
        """Compare each run's sealed manifest by what was asked of the run, not what it ran on.

        The kind of run, its status and its settings are compared. Everything else in it is
        provenance (code commit, inputs, lockfile, interpreter, Pandoc, time), which a snapshot
        already reports separately under `provenance` without making the outputs unequal, and
        the hashes of the files are not needed because the files themselves are compared.
        """
        if path.name == "manifest.json":
            value = json.loads(path.read_text(encoding="utf-8"))
            return {key: value.get(key) for key in
                    ("schema_version", "kind", "status", "report_id", "report_config", "parameters")}
        return super()._artifact_value(path)
