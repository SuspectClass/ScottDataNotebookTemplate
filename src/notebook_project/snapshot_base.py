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
import os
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
IGNORE_ERROR = "[snapshot.ignore_tsv_columns] maps a file name to a non-empty list of column names"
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


DEFAULT_SNAPSHOT_DIR = ".snapshots"  # relative to the project root; [snapshot] directory overrides


def snapshot_directory(table):
    """The configured snapshot directory: relative to the project root, and it may leave it."""
    value = table.get("directory", DEFAULT_SNAPSHOT_DIR)
    path = Path(value) if isinstance(value, str) else None
    if path is None or not value or path.is_absolute() or "\\" in value:
        raise ValueError(f"[snapshot] directory must be a relative path (it may start with ..): {value!r}")
    return value


DEFAULT_TIMEOUT = 120  # seconds per notebook cell; [snapshot] timeout overrides
START_TIMEOUT = 60     # seconds to wait for the kernel to start


def snapshot_timeout(table):
    value = table.get("timeout", DEFAULT_TIMEOUT)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"[snapshot] timeout must be a positive number of seconds: {value!r}")
    return value


def ignored_tsv_columns_setting(table):
    """``[snapshot.ignore_tsv_columns]``: file name -> columns left out of the comparison."""
    value = table.get("ignore_tsv_columns", {})
    if (not isinstance(value, dict) or not all(
            isinstance(columns, list) and columns and all(isinstance(c, str) and c for c in columns)
            for columns in value.values())):
        raise ValueError(IGNORE_ERROR)
    return {name: sorted(set(columns)) for name, columns in value.items()}


def parse_snapshot_settings(table):
    """Split a project's [snapshot] table into (comparison policy, cleanup enabled, keep_newest).

    Retention is housekeeping, not comparison policy: it is not recorded in captures
    and must not make two captures' policies differ. ``directory`` and ``timeout`` are
    read separately (``snapshot_directory``, ``snapshot_timeout``) and ignored here.
    ``ignore_tsv_columns`` changes what is compared, so it is part of the recorded policy.
    """
    table = dict(table)
    snapshot_directory(table)
    snapshot_timeout(table)
    table.pop("directory", None)
    table.pop("timeout", None)
    ignored = ignored_tsv_columns_setting(table)
    table.pop("ignore_tsv_columns", None)
    retention = table.pop("cleanup", {})
    keep = retention.get("keep_newest", 5)
    if (set(retention) - {"enabled", "keep_newest"} or not isinstance(retention.get("enabled", False), bool)
            or not isinstance(keep, int) or isinstance(keep, bool) or keep < 0):
        raise ValueError(CLEANUP_ERROR)
    policy = {"png": "pixels", "tsv": "ordered", **table}
    if (set(policy) != {"png", "tsv"} or policy["png"] not in {"pixels", "bytes"}
            or policy["tsv"] not in {"ordered", "unordered", "bytes"}):
        raise ValueError(POLICY_ERROR)
    if ignored:
        policy["ignore_tsv_columns"] = ignored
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
    * ``self.reports`` and ``self.members`` (see "Defaults driven by the project's
      reports"), which give the notebook, mode and required-export members;
    * ``source_inputs``, ``notebook_parameters`` and ``export_report``, which depend on how
      the project names its inputs and parameters and produces its report files.
      ``exports_directory``, ``linked_report_images``, ``ignore_png_copy`` and
      ``verification_summary`` have defaults you can override.
      ``make_mirror`` only prepares scratch space; notebooks run in the real project.

    A capture keeps the kernel spec it ran with (``jupyter/``) and the project's config
    and lockfile (``project/``). Override ``kernel_module`` and ``kernel_environment`` to
    change how the kernel is launched.
    """

    reports: list
    members: dict
    snapshot_dir: str = DEFAULT_SNAPSHOT_DIR  # [snapshot] directory
    timeout: int = DEFAULT_TIMEOUT            # [snapshot] timeout
    skip_git: bool = False  # set by --no-git: record that Git provenance was skipped

    selected_report: str | None
    selected_mode: str | None
    comparison_policy: dict
    cleanup_enabled: bool
    cleanup_keep: int
    config: str
    root: Path

    def __init__(self, root: Path, config: str, report: str | None = None, mode: str | None = None) -> None:
        raise NotImplementedError("A snapshot adapter defines its own constructor with this signature")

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
        # Normalized, not resolved: "../snapshots" must stay a sibling of the project.
        return Path(os.path.normpath(self.root / self.snapshot_dir))

    @property
    def diff_assets_dir(self):
        return Path(__file__).parent / "assets"

    @property
    def kernel_env_var(self):
        return "SNAPSHOT_KERNEL"

    @property
    def default_kernel_name(self):
        return "snapshot-project"

    # --- Defaults driven by the project's reports -----------------------------------------
    # A project fills ``self.reports`` (objects with ``id``, ``source``, ``slug`` and
    # ``required_artifacts``) and ``self.members`` (label -> (report, parameters, ...), one
    # per report and mode); the members below then follow. Override the small hooks to
    # change notebook names, a mode's parameters, or a mode's environment variables.

    def notebook_name_for(self, report):
        """Name of the generated .ipynb for a report (a scratch file, not your working copy)."""
        return f"{report.id}.ipynb"

    def mode_parameters(self, label):
        return self.members[label][1]

    def mode_environment(self, label):
        return {}

    @property
    def notebook_sources(self):
        return tuple((self.root / r.source, self.notebook_name_for(r)) for r in self.reports)

    @property
    def notebook_source(self):
        return self.notebook_sources[0][0]

    @property
    def notebook_name(self):
        return self.notebook_sources[0][1]

    def notebooks_for_mode(self, label):
        report = self.members[label][0]
        return ((self.root / report.source, self.notebook_name_for(report)),)

    @property
    def run_modes(self):
        modes = {}
        for label in self.members:
            modes[label] = {"parameters": self.mode_parameters(label)}
            if environment := self.mode_environment(label):
                modes[label]["environment"] = environment
        return modes

    @property
    def required_exports(self):
        return tuple(dict.fromkeys(name for report in self.reports for name in report.required_artifacts))

    def required_exports_for_mode(self, label):
        return tuple(self.members[label][0].required_artifacts)

    @property
    def self_test_report(self):
        label = next(iter(self.members))
        return Path(label) / EXPORTS_DIR / f"{self.members[label][0].slug}.md"

    def exports_directory(self, mirror):
        return mirror / EXPORTS_DIR

    def linked_report_images(self, run):
        """PNGs that belong to the report: by default every PNG in the exports."""
        return {str(p.relative_to(run)) for p in (run / EXPORTS_DIR).rglob("*.png")}

    def ignore_png_copy(self, relative, linked_images):
        return False

    def verification_summary(self, parameters):
        return {"parameters": parameters}

    def git_state(self):
        """The Git revision the run starts from, whether the tree is clean, and what differs.

        "Clean" means nothing differs from HEAD: no modified, staged or untracked
        (non-ignored) files. Only names are recorded, never file contents or hashes.

        Git being unavailable is a state we can describe, so it is recorded with a
        reason and the run continues: --no-git, git not installed, no repository, or a
        repository with no commits yet. A repository whose Git commands fail is a
        broken environment, and raises with Git's own message (use --no-git to skip).
        """
        def unavailable(reason):
            return {"commit": None, "clean": None, "changed_files": [], "note": reason}

        def git(*args, ok=(0,)):
            result = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)
            if result.returncode not in ok:
                raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()} "
                                   "(use --no-git to skip Git provenance)")
            return result

        if self.skip_git:
            return unavailable("skipped (--no-git)")
        if not any((directory / ".git").exists() for directory in (self.root, *self.root.parents)):
            return unavailable("not a Git repository")
        try:
            head = git("rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1))  # 1: no such commit
        except FileNotFoundError:
            return unavailable("git is not installed")
        if head.returncode:
            return unavailable("the repository has no commits yet")
        # -z: NUL-separated names, safe for spaces and newlines in file names.
        modified = git("diff", "--name-only", "--no-renames", "-z", "HEAD").stdout  # staged or not
        untracked = git("ls-files", "--others", "--exclude-standard", "-z").stdout  # not ignored
        changed = sorted({name for name in (modified + untracked).split("\0") if name})
        return {"commit": head.stdout.strip(), "clean": not changed, "changed_files": changed}

    def git_identity(self):
        return self._started["git"]

    def input_hashes(self):
        return self._started["inputs"]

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

    def execution_options(self, mirror):
        # A progress bar helps when you are watching and is noise in a log or CI, so show
        # it only when stderr is a terminal.
        return {"execution_timeout": self.timeout, "start_timeout": START_TIMEOUT,
                "progress_bar": sys.stderr.isatty()}

    def ignored_tsv_columns(self, path):
        """Columns left out when comparing this TSV ([snapshot.ignore_tsv_columns])."""
        return set(self.comparison_policy.get("ignore_tsv_columns", {}).get(path.name, ()))

    def project_dir(self, mirror):
        return self.root

    def begin_capture(self, snapshot):
        # Provenance describes the state the run STARTED from (see capture_metadata).
        self._started = {
            "git": self.git_state(),
            "inputs": {str(p.relative_to(self.base_dir)): self.sha256(p) for p in self.source_inputs},
        }
        git = self._started["git"]
        if git["clean"] is None:
            print(f"WARNING: no Git revision recorded ({git['note']}); this capture cannot be tied to a revision.",
                  file=sys.stderr)
        elif not git["clean"]:
            listed = ", ".join(git["changed_files"][:10]) + (" ..." if len(git["changed_files"]) > 10 else "")
            print(f"WARNING: capturing from an unclean working tree ({len(git['changed_files'])} changed file(s): "
                  f"{listed}). Results may not be reproducible from commit {git['commit'][:12]} alone.", file=sys.stderr)
        # Kept once, from the state the run starts with: the report config (compare and
        # verify rebuild the saved registry from it) and the lockfile (to rebuild the environment).
        self._saved_files = {}
        for name in self.saved_file_names(self.root):
            saved = snapshot / PROJECT_DIR / name
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.root / name, saved)
            self._saved_files[name] = self.sha256(saved)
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

    def saved_file_names(self, root):
        return [self.config, *([LOCKFILE] if (root / LOCKFILE).is_file() else [])]

    def capture_metadata(self):
        # The git, inputs and project/ entries describe the state the capture STARTED
        # from. Nothing re-checks them afterwards, so they do not prove that no file
        # changed while the notebooks ran.
        return {"snapshot_format": FORMAT_PROJECT_DIR, "config": self.config,
                "comparison_policy": self.comparison_policy,
                "selection": {"report": self.selected_report, "mode": self.selected_mode},
                "saved_files": self._saved_files}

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
            lock_hash = data["preserved"]["source"].get(LOCKFILE)
        else:
            actual = {p.relative_to(root).as_posix(): self.sha256(p) for p in root.rglob("*") if p.is_file()}
            if actual != data["saved_files"]:
                raise ValueError("Saved config/lockfile changed")
            lock_hash = data["saved_files"].get(LOCKFILE)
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
        if data["software"]["poetry_lock_sha256"] != lock_hash:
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
            header, body = rows[0], rows[1:]
            skip = self.ignored_tsv_columns(path)
            if skip:  # columns that legitimately differ between runs (see ignored_tsv_columns)
                keep = [index for index, name in enumerate(header) if name not in skip]
                header, body = [header[i] for i in keep], [[row[i] for i in keep] for row in body]
            return (header, sorted(body)) if self.comparison_policy["tsv"] == "unordered" else [header, *body]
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
