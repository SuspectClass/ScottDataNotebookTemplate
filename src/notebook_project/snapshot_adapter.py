"""Adapter that binds the shared snapshot behavior to this project's report registry."""
from pathlib import Path
import tomllib

from .config import load_reports, effective_parameters, relative_path
from .report_export import export_report
from .runner import source_files
from .snapshot_base import EXPORTS_DIR, SnapshotBase, check_report_ids, parse_snapshot_settings


class SnapshotAdapter(SnapshotBase):
    def __init__(self, root: Path, config="config/reports.toml", report=None, mode=None):
        self.root = root.resolve()
        self.config = str(relative_path(config))
        self.selected_report, self.selected_mode = report, mode
        with (self.root / self.config).open("rb") as stream:
            settings = tomllib.load(stream).get("snapshot", {})
        self.comparison_policy, self.cleanup_enabled, self.cleanup_keep = parse_snapshot_settings(settings)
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
    def notebook_source(self):
        return self.notebook_sources[0][0]

    @property
    def notebook_name(self):
        return self.notebook_sources[0][1]

    @property
    def notebook_sources(self):
        return tuple((self.root / r.source, f"{r.id}.ipynb") for r in self.reports)

    def notebooks_for_mode(self, label):
        r, _ = self.members[label]
        return ((self.root / r.source, f"{r.id}.ipynb"),)

    def code_files(self):
        files = source_files(self.root)
        if self.root / self.config not in files:
            files.append(self.root / self.config)
        return files

    @property
    def source_inputs(self):
        return sorted({self.root / r.input_root / name for r in self.reports for name in r.inputs})

    @property
    def run_modes(self):
        return {label: {"parameters": params} for label, (_, params) in self.members.items()}

    @property
    def required_exports(self):
        return tuple(dict.fromkeys(n for r in self.reports for n in r.required_artifacts))

    def required_exports_for_mode(self, label):
        return tuple(self.members[label][0].required_artifacts)

    @property
    def self_test_report(self):
        label = next(iter(self.members))
        return Path(label) / EXPORTS_DIR / f"{self.members[label][0].slug}.md"

    def notebook_parameters(self, label, notebook_path, mirror):
        r, params = self.members[label]
        return {**params, "PROJECT_ROOT": str(self.root),
                "INPUT_ROOT": str((self.root / r.input_root).resolve()),
                "OUTPUT_ROOT": str(self.exports_directory(mirror)),
                "TEMPLATE_NOTEBOOK_PATH": str(notebook_path), "REPORT_CONFIG": self.config, "REPORT_ID": r.id}

    def exports_directory(self, mirror):
        return mirror / EXPORTS_DIR

    def export_report(self, executed, mirror):
        report = next(r for r in self.reports if f"{r.id}.ipynb" == executed.name)
        export_report(executed, self.exports_directory(mirror), report)

    def linked_report_images(self, run):
        return {str(p.relative_to(run)) for p in (run / EXPORTS_DIR).rglob("*.png")}

    def ignore_png_copy(self, relative, linked_images):
        return False

    def verification_summary(self, parameters):
        return {"parameters": parameters}
