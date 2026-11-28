"""Project-independent snapshot behavior on top of the copied BaselineRunner.

A project subclasses SnapshotBase in its own snapshot_adapter.py, reads its own
configuration, and supplies the project-specific parts listed on the class. The project/ config and
lockfile layout, verification, the comparison-policy check, input-drift
reporting and the review warning live here, so a project with its own config format
does not have to rewrite them.
"""
from contextlib import contextmanager
from pathlib import Path
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

from .baseline_runner import BaselineRunner, _normalized_member


# --- Names inside a capture ---------------------------------------------------------
# The top level of a capture holds these fixed names plus one directory per report id,
# so a report id must not equal any of them (see ``check_report_ids``).
MANIFEST_FILE = "manifest.json"      # what was run; written by the copied core
COMPARISON_FILE = "comparison.json"  # written by repeat/compare
REVIEW_FILE = "review.html"          # written by repeat/compare
PROJECT_DIR = "project"              # a minimal copy of the project root: the config (at its
                                     # project-relative path) and the lockfile, so compare and
                                     # verify read an old capture with the config it was made with
JUPYTER_DIR = "jupyter"              # Jupyter data directory holding the kernel spec the run used
RESERVED_CAPTURE_NAMES = frozenset({MANIFEST_FILE, COMPARISON_FILE, REVIEW_FILE, PROJECT_DIR, JUPYTER_DIR})
EXPORTS_DIR = "exports"              # per-mode directory of report outputs (name used by the core)
LOCKFILE = "poetry.lock"

# --- Capture formats ------------------------------------------------------------------
FORMAT_PROJECT_DIR = "copied-runner-3"  # current: config and lockfile in project/
FORMAT_SAVED_DIR = "copied-runner-2"    # config and lockfile in saved/
FORMAT_PRESERVED = "copied-runner-1"    # full copies of source and inputs in preserved/
LEGACY_SAVED_DIR = "saved"
LEGACY_PRESERVED_DIR = "preserved"
KNOWN_FORMATS = frozenset({FORMAT_PROJECT_DIR, FORMAT_SAVED_DIR, FORMAT_PRESERVED})

# --- Kernel the notebooks run in -------------------------------------------------------
# Papermill starts a kernel by name, and Jupyter finds a kernel by name only as a
# kernel.json file in a kernels/<name>/ directory on its search path:
# https://jupyter-client.readthedocs.io/en/stable/kernels.html
# We write that file into the capture (JUPYTER_DIR) and point JUPYTER_PATH at it
# (https://docs.jupyter.org/en/latest/use/jupyter-directories.html), so nothing is
# installed globally and the capture records the interpreter and environment it ran with.
KERNEL_MODULE = "notebook_project.kernel"  # entry point of the network-guarded kernel
KERNEL_DISPLAY_NAME = "Snapshot project environment"
KERNEL_LANGUAGE = "python"
KERNEL_ENVIRONMENT = {
    # Matplotlib's non-interactive raster backend: renders to files with no display.
    # https://matplotlib.org/stable/users/explain/figure/backends.html
    "MPLBACKEND": "Agg",
    # Runs execute in the real project, so keep Python from writing __pycache__ there.
    # https://docs.python.org/3/using/cmdline.html#envvar-PYTHONDONTWRITEBYTECODE
    "PYTHONDONTWRITEBYTECODE": "1",
}

POLICY_ERROR = "Snapshot policy requires png=pixels|bytes and tsv=ordered|unordered|bytes"
CLEANUP_ERROR = "[snapshot.cleanup] accepts enabled = true|false and keep_newest = <non-negative integer>"


def relative_name(value):
    """A name recorded in a manifest must stay inside its capture."""
    path = Path(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value:
        raise ValueError(f"Expected a safe relative path: {value!r}")
    return path


def check_report_ids(ids):
    """A report id becomes a directory at the top of a capture, beside the fixed names."""
    clash = sorted(set(ids) & RESERVED_CAPTURE_NAMES)
    if clash:
        raise ValueError(f"Report id {clash[0]!r} is reserved for the capture layout "
                         f"(reserved: {', '.join(sorted(RESERVED_CAPTURE_NAMES))})")


def parse_snapshot_settings(table):
    """Split a project's [snapshot] table into (comparison policy, cleanup enabled, keep_newest).

    Retention is housekeeping, not comparison policy: it is not recorded in captures
    and must not make two captures' policies differ.
    """
    table = dict(table)
    retention = table.pop("cleanup", {})
    keep = retention.get("keep_newest", 5)
    if (set(retention) - {"enabled", "keep_newest"} or not isinstance(retention.get("enabled", False), bool)
            or not isinstance(keep, int) or isinstance(keep, bool) or keep < 0):
        raise ValueError(CLEANUP_ERROR)
    policy = {"png": "pixels", "tsv": "ordered", **table}
    if (set(policy) != {"png", "tsv"} or policy["png"] not in {"pixels", "bytes"}
            or policy["tsv"] not in {"ordered", "unordered", "bytes"}):
        raise ValueError(POLICY_ERROR)
    return policy, retention.get("enabled", False), keep


def describe_input_changes(before, after):
    """One line per input whose recorded hash differs between two captures."""
    before, after = before or {}, after or {}
    return [f"{name} ({'added' if name not in before else 'removed' if name not in after else 'changed'})"
            for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)]


class SnapshotBase(BaselineRunner):
    """Shared snapshot behavior. A project subclass must provide:

    * attributes ``root``, ``config`` (relative path of its config file),
      ``selected_report``, ``selected_mode``, ``comparison_policy``,
      ``cleanup_enabled``, ``cleanup_keep`` (see ``parse_snapshot_settings``);
    * a constructor ``(root, config, report=None, mode=None)``, which
      ``saved_adapter`` uses to rebuild the adapter from a capture's saved config;
    * ``code_files()``: the source files to hash, including the config file;
    * the abstract members of BaselineRunner that describe its reports, notebooks,
      exports and execution (``source_inputs``, ``run_modes``, ``make_mirror`` ...).
      ``make_mirror`` only prepares scratch space; notebooks run in the real project.

    A capture keeps the kernel spec it ran with (``jupyter/``) and the project's config
    and lockfile (``project/``). Override ``kernel_module`` and ``kernel_environment`` to
    change how the kernel is launched.
    """

    selected_report: str | None
    selected_mode: str | None
    comparison_policy: dict
    cleanup_enabled: bool
    cleanup_keep: int
    config: str
    root: Path

    def __init__(self, root: Path, config: str, report: str | None = None, mode: str | None = None) -> None:
        raise NotImplementedError("A snapshot adapter defines its own constructor with this signature")

    def code_files(self) -> list[Path]:
        raise NotImplementedError("A snapshot adapter must list the source files to hash")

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
    def diff_assets_dir(self):
        return Path(__file__).parent / "assets"

    @property
    def kernel_env_var(self):
        return "SNAPSHOT_KERNEL"

    @property
    def default_kernel_name(self):
        return "snapshot-project"

    def git_identity(self):
        if subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            return {"commit": None, "working_tree_status": "Git revision unavailable"}
        try:
            return super().git_identity()
        except subprocess.CalledProcessError:
            return {"commit": None, "working_tree_status": "Git revision unavailable"}

    def preview_sorts_rows(self, suffix):
        # Previews follow the comparison: only unordered TSV ignores row order.
        return suffix == ".tsv" and self.comparison_policy["tsv"] == "unordered"

    def include_artifact(self, relative):
        return Path(relative).parts[0] == EXPORTS_DIR

    @property
    def kernel_module(self):
        return KERNEL_MODULE

    @property
    def kernel_environment(self):
        return KERNEL_ENVIRONMENT

    def make_mirror(self, root):
        # Scratch space for this mode's exports. The kernel spec lives in the capture
        # and notebooks run in the real project, so nothing is copied here.
        root.mkdir(parents=True, exist_ok=True)
        return root

    def project_dir(self, mirror):
        return self.root

    def begin_capture(self, snapshot):
        self._jupyter_path = snapshot / JUPYTER_DIR
        spec = self._jupyter_path / "kernels" / self.default_kernel_name
        spec.mkdir(parents=True)
        (spec / "kernel.json").write_text(json.dumps({
            "argv": [sys.executable, "-m", self.kernel_module, "-f", "{connection_file}"],
            "display_name": KERNEL_DISPLAY_NAME, "language": KERNEL_LANGUAGE,
            "env": self.kernel_environment,
        }, indent=2) + "\n")

    def execution_environment(self, mirror):
        return {"JUPYTER_PATH": str(self._jupyter_path)}

    def save_config(self, mirror, snapshot):
        # Kept once, shared by all members: the report config (compare/verify rebuild the
        # saved registry from it) and the lockfile (to rebuild the environment).
        for name in self.saved_file_names(self.root):
            saved = snapshot / PROJECT_DIR / name
            if not saved.exists():
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.root / name, saved)

    def saved_file_names(self, root):
        return [self.config, *([LOCKFILE] if (root / LOCKFILE).is_file() else [])]

    def capture_metadata(self):
        return {"snapshot_format": FORMAT_PROJECT_DIR, "config": self.config,
                "comparison_policy": self.comparison_policy,
                "selection": {"report": self.selected_report, "mode": self.selected_mode},
                "saved_files": {name: self.sha256(self.root / name) for name in self.saved_file_names(self.root)},
                "code_hashes": {p.relative_to(self.root).as_posix(): self.sha256(p) for p in self.code_files()}}

    def saved_adapter(self, saved_root, data):
        """The adapter rebuilt from the configuration a capture was made with."""
        return type(self)(saved_root, data["config"], **data["selection"])

    @staticmethod
    def saved_root(capture, data):
        """Directory holding the config (and lockfile) a capture was made with."""
        fmt = data.get("snapshot_format")
        if fmt == FORMAT_PRESERVED:
            return capture / LEGACY_PRESERVED_DIR / "source"
        return capture / (LEGACY_SAVED_DIR if fmt == FORMAT_SAVED_DIR else PROJECT_DIR)

    def verify(self, destination):
        destination = destination.expanduser().resolve()
        data = json.loads((destination / MANIFEST_FILE).read_text())
        if data.get("snapshot_format") not in KNOWN_FORMATS:
            raise ValueError("Not a snapshot produced by the copied runner")
        for path in destination.rglob("*"):
            if path.is_symlink():
                raise ValueError("Symlinks are not allowed inside snapshot evidence")
        root = self.saved_root(destination, data)
        if data["snapshot_format"] == FORMAT_PRESERVED:
            inventories = {"source": data["preserved"]["source"], "inputs": data["preserved"]["inputs"]}
            for folder, expected in inventories.items():
                folder_root = destination / LEGACY_PRESERVED_DIR / folder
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
        saved = self.saved_adapter(root, data)
        if data.get("comparison_policy", saved.comparison_policy) != saved.comparison_policy:
            raise ValueError("Recorded comparison policy differs from saved configuration")
        for label, record in data["runs"].items():
            relative_name(label)
            for name in [*record["artifact_sha256"], *record["executed_notebooks"]]:
                relative_name(name)
            run = destination / label
            actual = {p.relative_to(run).as_posix(): self.sha256(p) for p in run.rglob("*") if p.is_file()}
            if actual != record["artifact_sha256"]:
                raise ValueError(f"Snapshot artifacts/notebooks changed: {label}")
        if data["snapshot_format"] == FORMAT_PRESERVED and data["inputs"] != data["preserved"]["inputs"]:
            raise ValueError("Recorded inputs differ from preserved input inventory")
        if data["software"]["poetry_lock_sha256"] != code_hashes.get(LOCKFILE):
            raise ValueError("Lockfile metadata differs from recorded source")
        result = BaselineRunner.verify(saved, destination)
        # Inputs are not stored in the capture; report whether the files it was run on
        # are still the same. Informational: changed inputs do not invalidate the
        # evidence (and must not block cleanup of old captures).
        current = {name: ("missing" if not (self.base_dir / name).is_file() else
                          "changed" if self.sha256(self.base_dir / name) != value else "same")
                   for name, value in data["inputs"].items()}
        result["inputs_current"] = {"matches": all(v == "same" for v in current.values()),
                                    "changed": sorted(n for n, v in current.items() if v == "changed"),
                                    "missing": sorted(n for n, v in current.items() if v == "missing")}
        for label, record in data["runs"].items():
            for name in saved.required_exports_for_mode(label):
                artifact = destination / label / EXPORTS_DIR / name
                if not artifact.is_file() or not artifact.stat().st_size:
                    raise ValueError(f"Required artifact is missing or empty: {name}")
                try:
                    saved._artifact_value(artifact)
                except (OSError, ValueError, zipfile.BadZipFile, ET.ParseError, SyntaxError) as error:
                    raise ValueError(f"Unreadable declared artifact: {name}") from error
            for name in record["executed_notebooks"]:
                relative_name(name)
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
        left = json.loads((baseline / MANIFEST_FILE).read_text())
        right = json.loads((candidate / MANIFEST_FILE).read_text())
        saved = self.saved_adapter(self.saved_root(baseline, left), left)
        result = BaselineRunner.compare(saved, baseline, candidate)
        if left.get("comparison_policy", saved.comparison_policy) != right.get("comparison_policy", saved.comparison_policy):
            result["differences"].append("Comparison policy differs")
            result["equal"] = False
            result["difference_count"] += 1
        return result

    def review_warning(self, baseline, candidate):
        # Different inputs explain many output differences, so say so at the top of the
        # review instead of leaving it in the collapsed provenance details.
        before = json.loads((baseline / MANIFEST_FILE).read_text()).get("inputs")
        after = json.loads((candidate / MANIFEST_FILE).read_text()).get("inputs")
        changes = describe_input_changes(before, after)
        if not changes:
            return None
        return ("INPUT FILES DIFFER: the baseline and the candidate were captured from different input "
                "files. Output differences below may come from this data change, not from code.", changes)

    def html_report(self, baseline, candidate, output, *, result=None):
        # HTML generation is also an evidence operation, not a corruption bypass.
        self.verify(baseline)
        self.verify(candidate)
        data = json.loads((baseline / MANIFEST_FILE).read_text())
        saved = self.saved_adapter(self.saved_root(baseline, data), data)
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
