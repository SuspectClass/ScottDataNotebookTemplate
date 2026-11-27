"""Project registry adapter for the copied BaselineRunner; no sibling imports."""
from contextlib import contextmanager
from pathlib import Path
import json
import tomllib
import shutil
import sys
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from .baseline_runner import BaselineRunner, _normalized_member
from .config import load_reports, effective_parameters, relative_path
from .report_export import export_report
from .runner import source_files, write_json


class SnapshotAdapter(BaselineRunner):
    def __init__(self, root: Path, config="config/reports.toml", report=None, mode=None):
        self.root = root.resolve()
        self.config = str(relative_path(config))
        self.selected_report, self.selected_mode = report, mode
        with (self.root / self.config).open("rb") as stream:
            table = dict(tomllib.load(stream).get("snapshot", {}))
        # Retention is housekeeping, not comparison policy: it is not recorded in
        # captures and must not make two captures' policies differ.
        retention = table.pop("cleanup", {})
        if (set(retention) - {"enabled", "keep_newest"} or not isinstance(retention.get("enabled", False), bool)
                or not isinstance(retention.get("keep_newest", 5), int) or isinstance(retention.get("keep_newest", 5), bool)
                or retention.get("keep_newest", 5) < 0):
            raise ValueError("[snapshot.cleanup] accepts enabled = true|false and keep_newest = <non-negative integer>")
        self.cleanup_enabled = retention.get("enabled", False)
        self.cleanup_keep = retention.get("keep_newest", 5)
        self.comparison_policy = {"png": "pixels", "tsv": "ordered", **table}
        if (set(self.comparison_policy) != {"png", "tsv"} or self.comparison_policy["png"] not in {"pixels", "bytes"}
                or self.comparison_policy["tsv"] not in {"ordered", "unordered", "bytes"}):
            raise ValueError("Snapshot policy requires png=pixels|bytes and tsv=ordered|unordered|bytes")
        reports = load_reports(self.root, self.config)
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
    def code_dir(self):
        return self.root

    @property
    def base_dir(self):
        return self.root

    @property
    def data_dir(self):
        return self.root

    @property
    def baseline_root(self):
        return self.root / ".snapshots"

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

    def git_identity(self):
        if subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            return {"commit": None, "working_tree_status": "Git revision unavailable"}
        try:
            return super().git_identity()
        except subprocess.CalledProcessError:
            return {"commit": None, "working_tree_status": "Git revision unavailable"}

    @property
    def source_inputs(self):
        return sorted({self.root / r.input_root / name for r in self.reports for name in r.inputs})

    @property
    def copy_ignore(self):
        return shutil.ignore_patterns(".git", ".venv", ".snapshots", "*.ipynb", "__pycache__")

    @property
    def run_modes(self):
        return {label: {"parameters": params} for label, (_, params) in self.members.items()}

    @property
    def required_exports(self):
        return tuple(dict.fromkeys(n for r in self.reports for n in r.required_artifacts))

    def required_exports_for_mode(self, label):
        return tuple(self.members[label][0].required_artifacts)

    @property
    def diff_assets_dir(self):
        return Path(__file__).parent / "assets"

    @property
    def self_test_report(self):
        label = next(iter(self.members))
        return Path(label) / "exports" / f"{self.members[label][0].slug}.md"

    @property
    def kernel_env_var(self):
        return "SNAPSHOT_KERNEL"

    @property
    def default_kernel_name(self):
        return "snapshot-project"  # Stable identity; actual run-local spec below.

    def make_mirror(self, root):
        mirror = root / "project"
        source = mirror / "code"
        source.mkdir(parents=True)
        files = source_files(self.root)
        if self.root / self.config not in files:
            files.append(self.root / self.config)
        for path in files:
            target = source / path.relative_to(self.root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        for path in self.source_inputs:
            relative = path.relative_to(self.root)
            target = mirror / "inputs" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            if self.sha256(path) != self.sha256(target):
                raise RuntimeError("Input changed while preserving snapshot")
        kernel = mirror / "jupyter/kernels" / self.default_kernel_name
        kernel.mkdir(parents=True)
        write_json(kernel / "kernel.json", {
            "argv": [sys.executable, "-m", "notebook_project.kernel", "-f", "{connection_file}"],
            "display_name": "Snapshot project environment", "language": "python",
            "env": {"MPLBACKEND": "Agg", "MPLCONFIGDIR": str(mirror / "matplotlib"),
                    "IPYTHONDIR": str(mirror / "ipython"), "PYTHONDONTWRITEBYTECODE": "1"},
        })
        return mirror

    def execution_environment(self, mirror):
        return {"JUPYTER_PATH": str(mirror / "jupyter"), "JUPYTER_RUNTIME_DIR": str(mirror / "runtime")}

    def execution_options(self, mirror):
        return {"execution_timeout": 120, "start_timeout": 60, "progress_bar": False}

    def notebook_parameters(self, label, notebook_path, mirror):
        r, params = self.members[label]
        return {**params, "PROJECT_ROOT": str(mirror / "code"),
                "INPUT_ROOT": str(mirror / "inputs" / r.input_root),
                "OUTPUT_ROOT": str(self.exports_directory(mirror)),
                "TEMPLATE_NOTEBOOK_PATH": str(notebook_path), "REPORT_CONFIG": self.config, "REPORT_ID": r.id}

    def exports_directory(self, mirror):
        return mirror / "exports"

    def export_report(self, executed, mirror):
        report = next(r for r in self.reports if f"{r.id}.ipynb" == executed.name)
        export_report(executed, self.exports_directory(mirror), report)

    def linked_report_images(self, run):
        return {str(p.relative_to(run)) for p in (run / "exports").rglob("*.png")}

    def ignore_png_copy(self, relative, linked_images):
        return False

    def verification_summary(self, parameters):
        return {"parameters": parameters}

    def preview_sorts_rows(self, suffix):
        # Previews follow the comparison: only unordered TSV ignores row order.
        return suffix == ".tsv" and self.comparison_policy["tsv"] == "unordered"

    def include_artifact(self, relative):
        return Path(relative).parts[0] == "exports"

    def preserve_snapshot(self, mirror, snapshot):
        # One preserved source/input tree, shared by all report/mode members.
        for folder, source in (("source", mirror / "code"), ("inputs", mirror / "inputs")):
            dest = snapshot / "preserved" / folder
            files = source_files(source) if folder == "source" else [p for p in source.rglob("*") if p.is_file()]
            if folder == "source" and source / self.config not in files:
                files.append(source / self.config)
            hashes = {p.relative_to(source).as_posix(): self.sha256(p) for p in files}
            if dest.exists():
                existing = {p.relative_to(dest).as_posix(): self.sha256(p) for p in dest.rglob("*") if p.is_file()}
                if existing != hashes:
                    raise RuntimeError("Source or inputs changed between snapshot members")
            else:
                for path in files:
                    target = dest / path.relative_to(source)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
            original_root = self.root if folder == "source" else self.root
            if any(self.sha256(original_root / name) != value for name, value in hashes.items()):
                raise RuntimeError("Source or inputs changed during snapshot execution")

    def capture_metadata(self):
        files = source_files(self.root)
        if self.root / self.config not in files:
            files.append(self.root / self.config)
        return {"snapshot_format": "copied-runner-1", "config": self.config,
                "comparison_policy": self.comparison_policy,
                "selection": {"report": self.selected_report, "mode": self.selected_mode},
                "preserved": {"source": {p.relative_to(self.root).as_posix(): self.sha256(p) for p in files},
                              "inputs": {p.relative_to(self.root).as_posix(): self.sha256(p) for p in self.source_inputs}}}

    def verify(self, destination):
        destination = destination.expanduser().resolve()
        data = json.loads((destination / "manifest.json").read_text())
        if data.get("snapshot_format") != "copied-runner-1":
            raise ValueError("Not a snapshot produced by the copied runner")
        for path in destination.rglob("*"):
            if path.is_symlink():
                raise ValueError("Symlinks are not allowed inside snapshot evidence")
        for folder in ("source", "inputs"):
            root = destination / "preserved" / folder
            actual = {p.relative_to(root).as_posix(): self.sha256(p) for p in root.rglob("*") if p.is_file()}
            if actual != data["preserved"][folder]:
                raise ValueError(f"Preserved {folder} inventory/hashes changed")
        saved = SnapshotAdapter(destination / "preserved/source", data["config"], **data["selection"])
        if data.get("comparison_policy", saved.comparison_policy) != saved.comparison_policy:
            raise ValueError("Recorded comparison policy differs from preserved configuration")
        for label, record in data["runs"].items():
            relative_path(label)
            for name in [*record["artifact_sha256"], *record["executed_notebooks"]]:
                relative_path(name)
            run = destination / label
            actual = {p.relative_to(run).as_posix(): self.sha256(p) for p in run.rglob("*") if p.is_file()}
            if actual != record["artifact_sha256"]:
                raise ValueError(f"Snapshot artifacts/notebooks changed: {label}")
        if data["inputs"] != data["preserved"]["inputs"]:
            raise ValueError("Recorded inputs differ from preserved input inventory")
        if data["software"]["poetry_lock_sha256"] != data["preserved"]["source"].get("poetry.lock"):
            raise ValueError("Lockfile metadata differs from preserved source")
        result = BaselineRunner.verify(saved, destination)
        for label, record in data["runs"].items():
            report = saved.members[label][0]
            for name in report.required_artifacts:
                artifact = destination / label / "exports" / name
                if not artifact.stat().st_size:
                    raise ValueError(f"Required artifact is empty: {name}")
                try:
                    saved._artifact_value(artifact)
                except (OSError, ValueError, zipfile.BadZipFile, ET.ParseError, SyntaxError) as error:
                    raise ValueError(f"Unreadable declared artifact: {name}") from error
            for name in record["executed_notebooks"]:
                relative_path(name)
                nb = json.loads((destination / label / name).read_text())
                if any(c["cell_type"] == "code" and "".join(c["source"]).strip() and c.get("execution_count") is None for c in nb["cells"]):
                    raise ValueError("Snapshot notebook has unexecuted cells")
        return result

    def _artifact_value(self, path):
        if path.suffix.lower() in {".png", ".tsv"} and self.comparison_policy[path.suffix.lower()[1:]] == "bytes":
            return path.read_bytes()
        if path.suffix.lower() == ".docx":
            # Only the configured incidental fields (default: core.xml created/modified)
            # are normalized; any other change to any part is a difference.
            with zipfile.ZipFile(path) as archive:
                return {n: _normalized_member(n, archive.read(n), self.ignored_zip_xml_fields)
                        for n in sorted(set(archive.namelist()))}
        if path.suffix.lower() == ".tsv":
            # Preserve report row order; source defaults to unordered TSV rows.
            import csv
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream, delimiter="\t"))
            if not rows or len(rows[0]) != len(set(rows[0])) or any(len(r) != len(rows[0]) for r in rows):
                raise ValueError("Malformed TSV")
            return (rows[0], sorted(rows[1:])) if self.comparison_policy["tsv"] == "unordered" else rows
        return super()._artifact_value(path)

    def compare(self, baseline, candidate):
        self.verify(baseline)
        self.verify(candidate)
        left = json.loads((baseline / "manifest.json").read_text())
        right = json.loads((candidate / "manifest.json").read_text())
        saved = SnapshotAdapter(baseline / "preserved/source", left["config"], **left["selection"])
        result = BaselineRunner.compare(saved, baseline, candidate)
        if left.get("comparison_policy", saved.comparison_policy) != right.get("comparison_policy", saved.comparison_policy):
            result["differences"].append("Comparison policy differs")
            result["equal"] = False
            result["difference_count"] += 1
        return result

    def html_report(self, baseline, candidate, output, *, result=None):
        # HTML generation is also an evidence operation, not a corruption bypass.
        self.verify(baseline)
        self.verify(candidate)
        data = json.loads((baseline / "manifest.json").read_text())
        saved = SnapshotAdapter(baseline / "preserved/source", data["config"], **data["selection"])
        return BaselineRunner.html_report(saved, baseline, candidate, output, result=result)

    def validate_cleanup(self, capture):
        self.verify(capture)

    @contextmanager
    def operation(self):
        self.baseline_root.mkdir(parents=True, exist_ok=True)
        lock = self.baseline_root / ".operation-lock"
        try:
            lock.mkdir()
        except FileExistsError:
            raise RuntimeError("Snapshot operation already active; inspect stale locks manually") from None
        try:
            yield
        finally:
            lock.rmdir()
