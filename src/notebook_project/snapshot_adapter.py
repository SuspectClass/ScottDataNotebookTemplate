"""Adapter that binds the shared snapshot behavior to this project's report registry."""
from pathlib import Path
import os
import tomllib

from .config import expand_inputs, load_reports, effective_parameters, location_base, relative_path, shared_root
from .report_export import export_report
from .snapshot_base import SnapshotBase, check_report_ids, parse_snapshot_settings, snapshot_directory, snapshot_timeout


class SnapshotAdapter(SnapshotBase):
    def __init__(self, root: Path, config="config/reports.toml", report=None, mode=None):
        self.root = root.resolve()
        self.config = str(relative_path(config))
        self.selected_report, self.selected_mode = report, mode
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
        if mode is not None and report is None:
            raise ValueError("--mode requires --report")
        self.reports = reports
        self.members = {}
        for r in reports:
            modes = [mode] if mode else ["default", *r.modes]
            for m in modes:
                params = effective_parameters(r, m)
                self.members[f"{r.id}/{m}"] = (r, params)

    @property
    def baseline_root(self):
        # Normalized, not resolved: "../snapshots" stays a sibling of the project (of the main
        # checkout, in a worktree; the default ".snapshots" stays in the worktree).
        return Path(os.path.normpath(location_base(self.root, self.snapshot_dir) / self.snapshot_dir))

    def input_directory(self, report):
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
        return sorted({path for r in self.reports for path in expand_inputs(self.input_directory(r), r.inputs)})

    def notebook_parameters(self, label, notebook_path, mirror):
        r, params = self.members[label]
        return {**params, "PROJECT_ROOT": str(self.root),
                "INPUT_ROOT": str(self.input_directory(r).resolve()),
                "OUTPUT_ROOT": str(self.exports_directory(mirror)),
                "TEMPLATE_NOTEBOOK_PATH": str(notebook_path), "REPORT_CONFIG": self.config, "REPORT_ID": r.id,
                "AUTOMATED_RUN": True}

    def export_report(self, executed, mirror):
        report = next(r for r in self.reports if f"{r.id}.ipynb" == executed.name)
        export_report(executed, self.exports_directory(mirror), report)

