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


SAVED_DIR = "saved"


def describe_input_changes(before, after):
    """One line per input whose recorded hash differs between two captures."""
    before, after = before or {}, after or {}
    return [f"{name} ({'added' if name not in before else 'removed' if name not in after else 'changed'})"
            for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)]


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
        # Inputs are read in place (they can be large). Hash them and the source now,
        # so a change during execution is detected afterwards.
        self._inputs_before = {path: self.sha256(path) for path in self.source_inputs}
        self._source_before = {path: self.sha256(path) for path in files}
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
                "INPUT_ROOT": str((self.root / r.input_root).resolve()),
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

    def check_stable_and_save_config(self, mirror, snapshot):
        # The report config (compare/verify rebuild the saved registry from it) and the
        # lockfile (to rebuild the environment) are kept once, shared by all members.
        for name in self.saved_file_names(mirror / "code"):
            saved, used = snapshot / SAVED_DIR / name, mirror / "code" / name
            if saved.exists():
                if self.sha256(saved) != self.sha256(used):
                    raise RuntimeError(f"{name} changed between snapshot members")
            else:
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(used, saved)
        if any(self.sha256(path) != value for path, value in self._source_before.items()):
            raise RuntimeError("Source changed during snapshot execution")
        if any(self.sha256(path) != value for path, value in self._inputs_before.items()):
            raise RuntimeError("Input changed during snapshot execution")

    def saved_file_names(self, root):
        return [self.config, *(["poetry.lock"] if (root / "poetry.lock").is_file() else [])]

    def capture_metadata(self):
        files = source_files(self.root)
        if self.root / self.config not in files:
            files.append(self.root / self.config)
        return {"snapshot_format": "copied-runner-2", "config": self.config,
                "comparison_policy": self.comparison_policy,
                "selection": {"report": self.selected_report, "mode": self.selected_mode},
                "saved_files": {name: self.sha256(self.root / name) for name in self.saved_file_names(self.root)},
                "code_hashes": {p.relative_to(self.root).as_posix(): self.sha256(p) for p in files}}

    @staticmethod
    def saved_root(capture, data):
        """Directory holding the config (and lockfile) a capture was made with."""
        if "preserved" in data:  # copied-runner-1 captures kept a full source copy
            return capture / "preserved/source"
        return capture / SAVED_DIR

    def verify(self, destination):
        destination = destination.expanduser().resolve()
        data = json.loads((destination / "manifest.json").read_text())
        if data.get("snapshot_format") not in {"copied-runner-1", "copied-runner-2"}:
            raise ValueError("Not a snapshot produced by the copied runner")
        for path in destination.rglob("*"):
            if path.is_symlink():
                raise ValueError("Symlinks are not allowed inside snapshot evidence")
        root = self.saved_root(destination, data)
        if "preserved" in data:
            inventories = {"source": data["preserved"]["source"], "inputs": data["preserved"]["inputs"]}
            for folder, expected in inventories.items():
                folder_root = destination / "preserved" / folder
                if folder == "inputs" and not folder_root.exists():
                    continue
                actual = {p.relative_to(folder_root).as_posix(): self.sha256(p) for p in folder_root.rglob("*") if p.is_file()}
                if actual != expected:
                    raise ValueError(f"Preserved {folder} inventory/hashes changed")
            code_hashes = data["preserved"]["source"]
        else:
            actual = {p.relative_to(root).as_posix(): self.sha256(p) for p in root.rglob("*") if p.is_file()}
            if actual != data["saved_files"]:
                raise ValueError("Saved config/lockfile changed")
            code_hashes = data["code_hashes"]
        saved = SnapshotAdapter(root, data["config"], **data["selection"])
        if data.get("comparison_policy", saved.comparison_policy) != saved.comparison_policy:
            raise ValueError("Recorded comparison policy differs from saved configuration")
        for label, record in data["runs"].items():
            relative_path(label)
            for name in [*record["artifact_sha256"], *record["executed_notebooks"]]:
                relative_path(name)
            run = destination / label
            actual = {p.relative_to(run).as_posix(): self.sha256(p) for p in run.rglob("*") if p.is_file()}
            if actual != record["artifact_sha256"]:
                raise ValueError(f"Snapshot artifacts/notebooks changed: {label}")
        if "preserved" in data and data["inputs"] != data["preserved"]["inputs"]:
            raise ValueError("Recorded inputs differ from preserved input inventory")
        if data["software"]["poetry_lock_sha256"] != code_hashes.get("poetry.lock"):
            raise ValueError("Lockfile metadata differs from recorded source")
        result = BaselineRunner.verify(saved, destination)
        # Inputs are not stored in the capture; report whether the files it was run on
        # are still the same. Informational: changed inputs do not invalidate the
        # evidence (and must not block cleanup of old captures).
        current = {name: ("missing" if not (self.root / name).is_file() else
                          "changed" if self.sha256(self.root / name) != value else "same")
                   for name, value in data["inputs"].items()}
        result["inputs_current"] = {"matches": all(v == "same" for v in current.values()),
                                    "changed": sorted(n for n, v in current.items() if v == "changed"),
                                    "missing": sorted(n for n, v in current.items() if v == "missing")}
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
        saved = SnapshotAdapter(self.saved_root(baseline, left), left["config"], **left["selection"])
        result = BaselineRunner.compare(saved, baseline, candidate)
        if left.get("comparison_policy", saved.comparison_policy) != right.get("comparison_policy", saved.comparison_policy):
            result["differences"].append("Comparison policy differs")
            result["equal"] = False
            result["difference_count"] += 1
        return result

    def review_warning(self, baseline, candidate):
        # Different inputs explain many output differences, so say so at the top of the
        # review instead of leaving it in the collapsed provenance details.
        before = json.loads((baseline / "manifest.json").read_text()).get("inputs")
        after = json.loads((candidate / "manifest.json").read_text()).get("inputs")
        changes = describe_input_changes(before, after)
        if not changes:
            return None
        return ("INPUT FILES DIFFER: the baseline and the candidate were captured from different input "
                "files. Output differences below may come from this data change, not from code.", changes)

    def html_report(self, baseline, candidate, output, *, result=None):
        # HTML generation is also an evidence operation, not a corruption bypass.
        self.verify(baseline)
        self.verify(candidate)
        data = json.loads((baseline / "manifest.json").read_text())
        saved = SnapshotAdapter(self.saved_root(baseline, data), data["config"], **data["selection"])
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
