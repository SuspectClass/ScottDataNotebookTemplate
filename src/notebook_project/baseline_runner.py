"""Shared command-line and comparison logic for notebook baseline adapters."""

from __future__ import annotations

import base64
from collections import Counter
from abc import ABC, abstractmethod
import csv
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import difflib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import NotRequired, TypedDict
import xml.etree.ElementTree as ET
from zipfile import ZipFile, is_zipfile

import papermill as pm
import jupytext

from civic_notebook_tools.project.ignore_patterns import matches_ignore_patterns


# Package part -> field name -> XML tag. Differences confined to these fields are
# incidental (generation timestamps) and are reported as ignored, not as changes.
# Fields match at any depth; adapters may supply a different table.
IGNORED_ZIP_XML_FIELDS: dict[str, dict[str, str]] = {
    "docProps/core.xml": {
        "created": "{http://purl.org/dc/terms/}created",
        "modified": "{http://purl.org/dc/terms/}modified",
    },
}


@dataclass(frozen=True)
class RunOutcome:
    """What one run left in its scratch area."""

    exports: Path  # the export tree the report step wrote
    executed: list[tuple[str, Path]]  # (notebook name, executed notebook) for each notebook of the run


class ReviewEntry(TypedDict):
    run: str
    status: str
    reason: str
    members: NotRequired[dict[str, list[str]]]


def exports_to_check(record: dict, required: tuple[str, ...], complete: bool) -> tuple[str, ...]:
    """The required exports a capture is held to when it is verified.

    A new capture (``complete``) must have every export the code requires now. An existing capture is held to
    the exports it recorded: its manifest lists and hashes every file it holds, and it was complete by the
    code of its day when it was captured and accepted. Requiring today's exports of it would make every new
    export fail the accepted capture, so the comparison could not be made. A file it lacks that is required
    now shows in a comparison as added.
    """
    if complete:
        return required
    return tuple(name for name in required if f"exports/{name}" in record["artifact_sha256"])


def _normalized_member(name: str, data: bytes, ignored: dict[str, dict[str, str]]) -> bytes:
    fields = ignored.get(name)
    if not fields:
        return data
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return data  # Not XML: compare the raw bytes.
    tags = set(fields.values())
    for element in root.iter():
        if element.tag in tags:
            element.text = None
    return ET.canonicalize(ET.tostring(root, encoding="unicode")).encode()


def _zip_members(path: Path) -> dict[str, Counter[bytes]]:
    members: dict[str, Counter[bytes]] = {}
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            members.setdefault(entry.filename, Counter())[archive.read(entry)] += 1
    return members


def _zip_changes(left: Path, right: Path, ignored: dict[str, dict[str, str]]) -> dict[str, list[str]]:
    a, b = _zip_members(left), _zip_members(right)
    changes = {
        "added": sorted(b.keys() - a.keys()),
        "removed": sorted(a.keys() - b.keys()),
        "changed": [],
        "ignored": [],
    }
    for name in sorted(a.keys() & b.keys()):
        if a[name] == b[name]:
            continue
        normalized = []
        for members in (a[name], b[name]):
            counts: Counter[bytes] = Counter()
            for data, count in members.items():
                counts[_normalized_member(name, data, ignored)] += count
            normalized.append(counts)
        changes["ignored" if normalized[0] == normalized[1] else "changed"].append(name)
    return changes


def _office_member_diff(name: str, before: list[bytes], after: list[bytes]) -> str:
    if len(before) != 1 or len(after) != 1:
        return "Package member has duplicate entries."
    try:
        lines = []
        for content in (before[0], after[0]):
            if Path(name).suffix.lower() in {".xml", ".rels"}:
                root = ET.fromstring(content)
                ET.indent(root)
                lines.append(ET.tostring(root, encoding="unicode").splitlines())
            else:
                lines.append(content.decode().splitlines())
    except (UnicodeDecodeError, ET.ParseError):
        return "Binary package member differs or XML could not be parsed."
    return "\n".join(difflib.unified_diff(
        lines[0], lines[1], fromfile=f"baseline/{name}", tofile=f"candidate/{name}", lineterm="",
    )) or "Package member bytes differ."


class BaselineRunner(ABC):
    """Shared capture, comparison, and review workflow for notebook projects."""

    @property
    @abstractmethod
    def code_dir(self) -> Path: ...

    @property
    @abstractmethod
    def base_dir(self) -> Path: ...

    @property
    @abstractmethod
    def notebook_source(self) -> Path: ...

    @property
    @abstractmethod
    def notebook_name(self) -> str: ...

    @property
    def notebook_sources(self) -> tuple[tuple[Path, str], ...]:
        """Source notebooks to execute together for one complete artifact capture."""
        return ((self.notebook_source, self.notebook_name),)

    @property
    @abstractmethod
    def data_dir(self) -> Path: ...

    @property
    @abstractmethod
    def baseline_root(self) -> Path: ...

    @property
    @abstractmethod
    def source_inputs(self) -> list[Path]: ...

    @property
    @abstractmethod
    def run_settings(self) -> dict: ...

    @property
    @abstractmethod
    def required_exports(self) -> tuple[str, ...]: ...

    @property
    @abstractmethod
    def diff_assets_dir(self) -> Path: ...

    @property
    @abstractmethod
    def self_test_report(self) -> Path: ...

    @property
    @abstractmethod
    def kernel_env_var(self) -> str: ...

    @property
    @abstractmethod
    def default_kernel_name(self) -> str: ...

    @abstractmethod
    def make_mirror(self, root: Path) -> Path: ...

    @abstractmethod
    def export_report(self, executed: Path, mirror: Path) -> None: ...

    @abstractmethod
    def exports_directory(self, mirror: Path) -> Path: ...

    @abstractmethod
    def linked_report_images(self, run: Path) -> set[str]: ...

    @abstractmethod
    def ignore_png_copy(self, relative: str, linked_images: set[str]) -> bool: ...

    @abstractmethod
    def verification_summary(self, parameters: dict) -> dict: ...

    def configure_input_dir(self, path: Path) -> None:
        """Allow project adapters to select a parallel input tree."""
        raise NotImplementedError("This baseline adapter does not support input-directory overrides")

    def notebooks_for_run(self, label: str) -> tuple[tuple[Path, str], ...]:
        """Notebooks executed for one run label (default: all configured notebooks)."""
        return self.notebook_sources

    def required_exports_for_run(self, label: str) -> tuple[str, ...]:
        return self.required_exports

    def notebook_parameters(self, label: str, notebook_path: Path, mirror: Path) -> dict:
        return {**self.run_settings[label].get("parameters", {}), "TEMPLATE_NOTEBOOK_PATH": str(notebook_path)}

    def execution_environment(self, mirror: Path) -> dict[str, str]:
        return {}

    def execution_options(self, mirror: Path) -> dict:
        return {}

    def input_hashes(self) -> dict[str, str]:
        """Template patch: input hashes recorded in the manifest (default: hashed now)."""
        return {str(path.relative_to(self.base_dir)): self.sha256(path) for path in self.source_inputs}

    def begin_capture(self, snapshot: Path) -> None:
        """Template patch: called once with the empty capture directory before any run."""

    @abstractmethod
    def project_dir(self, mirror: Path) -> Path:
        """Template patch: directory the notebook executes in (the real project)."""

    def capture_metadata(self) -> dict:
        return {}

    @property
    def ignored_zip_xml_fields(self) -> dict[str, dict[str, str]]:
        """Package part -> field name -> XML tag whose differences are incidental."""
        return IGNORED_ZIP_XML_FIELDS

    @contextmanager
    def capture_workspace(self, parent: Path):
        # Retain interrupted/failed workspaces for diagnosis; remove only on success.
        # Beside the snapshot, not under TMPDIR, so that what is kept is found with it.
        path = Path(tempfile.mkdtemp(prefix=".snapshot-work-", dir=parent))
        try:
            yield str(path)
        except BaseException:
            print(f"Snapshot failure workspace retained: {path}", file=sys.stderr)
            raise
        else:
            shutil.rmtree(path)

    def sha256(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()


    def external_version(self, executable: str, *args: str) -> str | None:
        """Return a tool's first version line, or None when it is unavailable."""
        path = shutil.which(executable)
        if path is None:
            return None
        result = subprocess.run([path, *args], text=True, capture_output=True, check=False)
        if result.returncode:
            return None
        return next((line.strip() for line in result.stdout.splitlines() if line.strip()), None)


    def _package_version(self, distribution: str) -> str | None:
        try:
            return version(distribution)
        except PackageNotFoundError:
            return None


    def _artifact_value(self, path: Path):
        """Return stable comparison values for known artifact formats."""
        if path.suffix.lower() == ".ipynb":
            # Keep the executed notebook in each capture and verify that it ran
            # without errors, but compare its rendered deliverables instead of the
            # large, hard-to-review notebook serialization.
            return "EXECUTED_NOTEBOOK_CAPTURED_AND_ERROR_CHECKED"
        if path.suffix.lower() == ".png":
            try:
                from PIL import Image
                image = Image.open(path).convert("RGBA")
                return (image.size, image.tobytes())
            except ImportError:
                return path.read_bytes()
        if path.suffix.lower() == ".tsv":
            with path.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream, delimiter="\t")
                fields = list(reader.fieldnames or ())
                rows = list(reader)
                ignored_columns = self.ignored_tsv_columns(path)
                if ignored_columns:
                    fields = [field for field in fields if field not in ignored_columns]
                    rows = [{key: value for key, value in row.items() if key in fields} for row in rows]
                stable_rows = [tuple(sorted(row.items())) for row in rows]
                return (tuple(fields), tuple(sorted(stable_rows)))
        return path.read_bytes()


    def compare(self, baseline: Path, candidate: Path, *, only: str | None = None) -> dict:
        """Compare captured outputs, preserving a path-level list of discrepancies."""
        baseline = baseline.expanduser().resolve()
        candidate = candidate.expanduser().resolve()
        expected = json.loads((baseline / "manifest.json").read_text(encoding="utf-8"))
        actual = json.loads((candidate / "manifest.json").read_text(encoding="utf-8"))
        entries = []
        ignored = []
        equivalent = []
        left_runs, right_runs = set(expected["runs"]), set(actual["runs"])
        if only is not None:  # template patch: compare one run of captures that may hold several
            chosen = {label for label in left_runs | right_runs if label.split("/")[0] == only}  # <report>/<mode>
            if not chosen:
                raise ValueError(f"Neither capture holds the report {only!r}")
            left_runs, right_runs = left_runs & chosen, right_runs & chosen
        run_changes = {"added": sorted(right_runs - left_runs), "removed": sorted(left_runs - right_runs)}
        for label in sorted(left_runs | right_runs):
            left, right = baseline / label, candidate / label
            left_files = self._review_files(left) if label in left_runs else set()
            right_files = self._review_files(right) if label in right_runs else set()
            for name in sorted(left_files | right_files):
                entry = {"run": label, "path": name}
                a, b = left / name, right / name
                if name not in left_files:
                    entries.append({**entry, "status": "added", "reason": "missing from baseline"})
                elif name not in right_files:
                    entries.append({**entry, "status": "removed", "reason": "missing from candidate"})
                else:
                    try:
                        if is_zipfile(a) and is_zipfile(b):
                            if a.read_bytes() == b.read_bytes():
                                continue
                            changes = _zip_changes(a, b, self.ignored_zip_xml_fields)
                            if changes["ignored"]:
                                ignored.append({
                                    **entry, "members": changes["ignored"],
                                    "fields": {m: sorted(self.ignored_zip_xml_fields.get(m, {})) for m in changes["ignored"]},
                                })
                            if any(changes[key] for key in ("added", "removed", "changed")):
                                entries.append({**entry, "status": "changed", "reason": "package contents differ",
                                                "members": changes})
                            elif not changes["ignored"]:
                                equivalent.append(entry)
                        elif self._artifact_value(a) != self._artifact_value(b):
                            reason = "differs; row order ignored" if a.suffix.lower() == ".tsv" else "differs"
                            entries.append({**entry, "status": "changed", "reason": reason})
                    except Exception as exc:
                        entries.append({**entry, "status": "changed", "reason": f"could not compare ({exc})"})
        differences = [f"{item['run']}/{item['path']}: {item['reason']}" for item in entries]
        if any(run_changes.values()):
            differences.insert(0, "manifest.json: the runs differ")
        provenance = {
            key: {"baseline": expected.get(key), "candidate": actual.get(key)}
            for key in ("source", "source_sha256", "git", "python", "papermill", "kernel_name", "software", "inputs")
            if expected.get(key) != actual.get(key)
        }
        return {
            "equal": not differences, "difference_count": len(differences), "differences": differences,
            "entries": entries, "run_changes": run_changes, "ignored_package_metadata": ignored,
            "equivalent_packages": equivalent, "provenance_equal": not provenance, "provenance": provenance,
        }


    def git_identity(self) -> dict[str, str | dict[str, str]]:
        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args], cwd=self.code_dir, text=True, stderr=subprocess.DEVNULL
            ).strip()

        return {
            "commit": git("rev-parse", "HEAD"),
            "working_tree_status": git("status", "--porcelain"),
            "tracked_diff_sha256": hashlib.sha256(
                subprocess.check_output(["git", "diff", "HEAD", "--"], cwd=self.code_dir)
            ).hexdigest(),
            "working_tree_files_sha256": {
                str(path.relative_to(self.code_dir)): self.sha256(path)
                for path in sorted(self.code_dir.rglob("*"))
                if path.is_file()
                and not any(part.startswith(".snapshot-work-") for part in path.relative_to(self.code_dir).parts)
                and not set(path.relative_to(self.code_dir).parts).intersection(
                    {".git", ".venv", "__pycache__", ".pytest_cache", "tmp", ".notebook-baselines", ".snapshots", ".runs", ".mypy_cache", ".ruff_cache"}
                )
            },
        }


    def execute_run(self, label: str, kernel_name: str, workspace: Path) -> RunOutcome:
        """Run the notebooks of run `label` in a scratch area and export the report from each.

        Everything is created under `workspace`; nothing is copied anywhere else. A capture
        calls this once per run, and `poe execute` calls it for the one run it wants.
        """
        run_config = self.run_settings[label]
        mirror = self.make_mirror(workspace / f"{label}-workspace")
        exports = self.exports_directory(mirror)
        # The exports must start empty: whatever describes the run (see finalize_exports) says the
        # folder holds this run's output, which would be false over files that were already there.
        # A fresh mirror is empty; an adapter whose mirror is a copy of a project may not be.
        if stale := sorted(p.relative_to(exports).as_posix() for p in exports.rglob("*")
                       if p.is_file() and not matches_ignore_patterns(p)):
            raise FileExistsError(f"The exports must be empty before a run, but hold: {', '.join(stale[:10])}")
        executed_notebooks: list[tuple[str, Path]] = []
        for notebook_source, notebook_name in self.notebooks_for_run(label):
            notebook_path = workspace / f"{label}-materialized" / notebook_name
            notebook_path.parent.mkdir(parents=True, exist_ok=True)
            jupytext.write(jupytext.read(str(notebook_source)), str(notebook_path), fmt="ipynb")
            executed = workspace / f"{label}-executed" / notebook_name
            executed.parent.mkdir(parents=True, exist_ok=True)
            run_environment = {**run_config.get("environment", {}), **self.execution_environment(mirror)}
            prior_values = {key: os.environ.get(key) for key in run_environment}
            os.environ.update({str(key): str(value) for key, value in run_environment.items()})
            parameters = self.notebook_parameters(label, notebook_path, mirror)
            try:
                pm.execute_notebook(
                    str(notebook_path),
                    str(executed),
                    kernel_name=kernel_name,
                    parameters=parameters,
                    cwd=str(self.project_dir(mirror)),
                    **{"log_output": True, **self.execution_options(mirror)},  # an adapter may turn the log off
                )
            finally:
                for key, prior_value in prior_values.items():
                    if prior_value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = prior_value

            self.export_report(executed, mirror)
            notebook_data = json.loads(executed.read_text(encoding="utf-8"))
            recorded_parameters = notebook_data.get("metadata", {}).get("papermill", {}).get("parameters", {})
            if any(recorded_parameters.get(key) != value for key, value in parameters.items()):
                raise RuntimeError(
                    f"Papermill recorded parameters {recorded_parameters!r} "
                    f"for {notebook_name}; expected {parameters!r}"
                )
            errors = [
                cell.get("id", f"cell-{index}")
                for index, cell in enumerate(notebook_data.get("cells", []))
                if any(output.get("output_type") == "error" for output in cell.get("outputs", []))
            ]
            if errors:
                raise RuntimeError(f"Notebook contains error outputs in {notebook_name}: {', '.join(errors)}")
            executed_notebooks.append((notebook_name, executed))
        self.finalize_exports(label, exports)
        return RunOutcome(exports, executed_notebooks)

    def finalize_exports(self, label: str, exports: Path) -> None:
        """Called once a run's report is exported and its notebooks are checked.

        An adapter can add what describes the run (for example a manifest of what is in
        `exports`) here, so every use of `execute_run` produces it. `execute_run` has already refused
        to start unless `exports` was empty, so the folder holds exactly this run's output.
        The default does nothing.
        """

    def capture(self, destination: Path, kernel_name: str) -> None:
        destination = destination.expanduser().resolve()
        if destination.exists():
            raise FileExistsError(
                f"Refusing to replace existing baseline: {destination}\n"
                "Choose a new destination to capture a separate baseline."
            )
        missing_sources = [source for source, _ in self.notebook_sources if not source.is_file()]
        if missing_sources:
            raise FileNotFoundError("Notebook sources are missing:\n" + "\n".join(map(str, missing_sources)))
        missing = [path for path in self.source_inputs if not path.is_file()]
        if missing:
            raise FileNotFoundError("Required baseline inputs are missing:\n" + "\n".join(map(str, missing)))

        destination.parent.mkdir(parents=True, exist_ok=True)
        with self.capture_workspace(destination.parent) as temp:
            temp_root = Path(temp)
            snapshot = temp_root / "baseline"
            snapshot.mkdir()
            self.begin_capture(snapshot)
            records = {}
            source_records = [
                {
                    "source": str(source.relative_to(self.code_dir)),
                    "source_sha256": self.sha256(source),
                    "notebook_name": name,
                }
                for source, name in self.notebook_sources
            ]
            for label in self.run_settings:
                run_dir = temp_root / label
                run_dir.mkdir(parents=True)
                ran = self.execute_run(label, kernel_name, temp_root)
                executed_notebooks = []
                for notebook_name, executed in ran.executed:
                    # Keep both executed notebooks; their report artifacts share
                    # the clean mirror export tree and are copied after both runs.
                    notebook_relative = Path("notebooks") / notebook_name
                    captured_notebook = run_dir / notebook_relative
                    captured_notebook.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(executed, captured_notebook)
                    executed_notebooks.append(notebook_relative.as_posix())
                shutil.copytree(ran.exports, run_dir / "exports")
                shutil.copytree(run_dir, snapshot / label)
                records[label] = {
                    "executed_notebooks": executed_notebooks,
                    "exports_directory": "exports",
                    "artifact_sha256": {
                        str(path.relative_to(run_dir)): self.sha256(path)
                        for path in sorted(run_dir.rglob("*"))
                        if path.is_file() and not matches_ignore_patterns(path)
                    },
                }

            manifest = {
                "captured_at_utc": datetime.now(timezone.utc).isoformat(),
                "source": str(self.notebook_source.relative_to(self.code_dir)),
                "source_sha256": self.sha256(self.notebook_source),
                "notebook_sources": source_records,
                "git": self.git_identity(),
                "python": sys.version,
                "papermill": pm.__version__,
                "software": {
                    "poetry": self.external_version("poetry", "--version"),
                    "pandoc": self.external_version("pandoc", "--version"),
                    "jupytext": self._package_version("jupytext"),
                    "poetry_lock_sha256": self.sha256(self.code_dir / "poetry.lock")
                    if (self.code_dir / "poetry.lock").is_file() else None,
                },
                "kernel_name": kernel_name,
                "inputs": self.input_hashes(),
                "runs": records,
                **self.capture_metadata(),
            }
            (snapshot / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
            self.verify(snapshot, complete=True)
            # Publish only after all runs complete; baseline replacement is never automatic.
            if destination.exists():
                raise FileExistsError(f"Refusing to replace existing baseline: {destination}")
            snapshot.rename(destination)


    def verify(self, destination: Path, *, complete: bool = False) -> dict:
        """Validate configured notebook executions, capture metadata, and required exports.

        ``complete`` is for a capture just made or about to be accepted; see ``exports_to_check``.
        """
        destination = destination.expanduser().resolve()
        manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
        expected_runs = self.run_settings
        if set(manifest.get("runs", {})) != set(expected_runs):
            raise RuntimeError(f"Expected the configured runs, found {sorted(manifest.get('runs', {}))}")
        verified = {}
        for label, run_config in expected_runs.items():
            run = destination / label
            run_record = manifest["runs"][label]
            notebook_paths = run_record.get("executed_notebooks")
            if notebook_paths is None:
                notebook_paths = [run_record.get("executed_notebook", "executed.ipynb")]
            if not notebook_paths:
                raise RuntimeError(f"{label}: capture does not list an executed notebook")
            notebook_parameters = []
            for notebook_relative in notebook_paths:
                notebook_path = run / notebook_relative
                if not notebook_path.is_file():
                    raise RuntimeError(f"{label}: executed notebook is missing: {notebook_relative}")
                notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
                parameters = notebook.get("metadata", {}).get("papermill", {}).get("parameters", {})
                notebook_parameters.append(parameters)
                expected_parameters = run_config.get("parameters", {})
                if any(parameters.get(key) != value for key, value in expected_parameters.items()):
                    raise RuntimeError(
                        f"{label}/{notebook_relative}: Papermill parameters recorded as {parameters!r}; "
                        f"expected {expected_parameters!r}"
                    )
                errors = [
                    cell.get("id", f"cell-{index}")
                    for index, cell in enumerate(notebook.get("cells", []))
                    if any(output.get("output_type") == "error" for output in cell.get("outputs", []))
                ]
                if errors:
                    raise RuntimeError(
                        f"{label}/{notebook_relative}: notebook has error outputs in {', '.join(errors)}"
                    )
            exports = run / "exports"
            required = exports_to_check(run_record, self.required_exports_for_run(label), complete)
            missing = [name for name in required if not (exports / name).is_file()]
            if missing:
                raise RuntimeError(f"{label}: required exports missing: {', '.join(missing)}")
            verified[label] = {
                "executed_notebooks": notebook_paths,
                **self.verification_summary(notebook_parameters[-1]),
                "error_outputs": 0,
                "export_files": sum(path.is_file() and not matches_ignore_patterns(path) for path in exports.rglob("*")),
            }
        return {"verified": True, "runs": verified}


    def ignored_tsv_columns(self, path: Path) -> set[str]:
        """TSV columns excluded from comparison for this file (default: none).

        FlockData used this for a redaction-dependent source manifest's byte count
        and hash columns; that project-specific rule is now an adapter hook.
        """
        return set()

    def preview_sorts_rows(self, suffix: str) -> bool:
        """Whether text previews of this table type sort rows (as the comparison does)."""
        return True

    def include_artifact(self, relative: str) -> bool:
        return True

    def _review_files(self, run: Path) -> set[str]:
        linked_images = self.linked_report_images(run)
        return {
            str(path.relative_to(run))
            for path in run.rglob("*")
            if path.is_file()
            and not matches_ignore_patterns(path)
            and self.include_artifact(str(path.relative_to(run)))
            and path.suffix.lower() != ".ipynb"
            and not self.ignore_png_copy(str(path.relative_to(run)), linked_images)
        }


    def _review_diff(self, left: Path | None, right: Path | None, relative: str) -> str:
        """Return a compact, format-aware preview of an already-normalized diff."""
        suffix = Path(relative).suffix.lower()
        if suffix in {".md", ".txt", ".sql", ".csv", ".tsv", ".json"}:
            def lines(path: Path) -> list[str]:
                if suffix == ".tsv":
                    with path.open(encoding="utf-8-sig", errors="replace", newline="") as stream:
                        reader = csv.reader(stream, delimiter="\t")
                        rows = list(reader)
                    body = sorted(rows[1:]) if self.preview_sorts_rows(suffix) else rows[1:]
                    return (["\t".join(rows[0])] if rows else []) + ["\t".join(row) for row in body]
                if suffix == ".csv":
                    with path.open(encoding="utf-8-sig", errors="replace", newline="") as stream:
                        rows = list(csv.reader(stream))
                    body = sorted(rows[1:]) if self.preview_sorts_rows(suffix) else rows[1:]
                    return ([",".join(rows[0])] if rows else []) + [",".join(row) for row in body]
                if suffix == ".json":
                    try:
                        return json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=2, sort_keys=True).splitlines()
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        pass
                return path.read_text(encoding="utf-8", errors="replace").splitlines()

            diff = list(difflib.unified_diff(
                lines(left) if left else [], lines(right) if right else [],
                fromfile=relative if left else "/dev/null",
                tofile=relative if right else "/dev/null", lineterm="", n=2,
            ))
            return "\n".join(diff) or "No textual preview available; normalized comparison found a difference."
        if suffix == ".docx":
            import zipfile
            import xml.etree.ElementTree as ET
            def document_lines(path):
                if path is None:
                    return []
                with zipfile.ZipFile(path) as archive:
                    root = ET.fromstring(archive.read("word/document.xml"))
                    return [text for text in root.itertext() if text.strip()]
            before, after = document_lines(left), document_lines(right)
            docx_diff = "\n".join(difflib.unified_diff(before, after,
                    fromfile=relative if left else "/dev/null", tofile=relative if right else "/dev/null", lineterm=""))
            if left and right:
                a, b = self._artifact_value(left), self._artifact_value(right)
                if isinstance(a, dict) and isinstance(b, dict):
                    parts = [name for name in sorted(set(a) | set(b)) if a.get(name) != b.get(name)]
                    return "Changed document parts: " + ", ".join(parts) + "\n" + docx_diff
            return docx_diff or "No visible text change; document structure differs."
        if suffix == ".png":
            if left is None or right is None:
                return "PNG present only on the candidate side." if left is None else "PNG present only on the baseline side."
            try:
                from PIL import Image
                with Image.open(left) as a, Image.open(right) as b:
                    return f"PNG pixels differ. Baseline size: {a.size}; candidate size: {b.size}."
            except Exception:
                return "PNG binary content differs."
        return "Binary content differs."


    def _image_compare_html(self, left: Path | None, right: Path | None) -> str:
        """Embed available PNGs so the review can be opened independently."""
        figures = []
        for label, path in (("Baseline", left), ("Candidate", right)):
            if path is None:
                preview = "<p>Missing</p>"
            else:
                encoded = base64.b64encode(path.read_bytes()).decode("ascii")
                preview = f'<img src="data:image/png;base64,{encoded}" alt="{label} PNG image">'
            figures.append(f"<figure><figcaption>{label}</figcaption>{preview}</figure>")
        return '<div class="image-compare">' + "".join(figures) + "</div>"

    def review_warning(self, baseline: Path, candidate: Path) -> tuple[str, list[str]] | None:
        """Template patch: a (message, items) warning shown above the review's change list."""
        return None

    def html_report(self, baseline: Path, candidate: Path, output: Path, *, result: dict | None = None) -> dict:
        """Render the same comparison used by the command line."""
        baseline, candidate, output = (p.expanduser().resolve() for p in (baseline, candidate, output))
        if result is None:
            result = self.compare(baseline, candidate)
        grouped: dict[str, dict[str, ReviewEntry]] = {}
        counts = dict.fromkeys(("added", "removed", "changed"), 0)
        for entry in result["entries"]:
            counts[entry["status"]] += 1
            grouped.setdefault(entry["path"], {})[entry["run"]] = entry.copy()
        total = sum(counts.values())
        output.parent.mkdir(parents=True, exist_ok=True)
        cards = []
        diff_payload: dict[str, str] = {}

        def render_diff(preview: str) -> str:
            if not preview.startswith("--- "):
                return f"<pre>{html.escape(preview)}</pre>"
            diff_id = f"diff-{len(diff_payload) + 1}"
            diff_payload[diff_id] = preview
            return f'<div class="diff2html" id="{diff_id}"></div>'

        for relative, run_entries in sorted(grouped.items()):
            entries = list(run_entries.values())
            suffix = Path(relative).suffix.lower()
            statuses = {entry["status"] for entry in entries}
            overall = next(iter(statuses)) if len(statuses) == 1 else "changed"
            run_fragments = []
            for entry in entries:
                label, status = entry["run"], entry["status"]
                side = {"added": "Candidate only", "removed": "Baseline only"}.get(status, "Baseline → Candidate")
                left, right = baseline / label / relative, candidate / label / relative
                if suffix == ".png" and not entry["reason"].startswith("could not compare"):
                    body = self._image_compare_html(
                        left if status != "added" else None, right if status != "removed" else None,
                    )
                elif "members" in entry:
                    changes = {key: names for key, names in entry["members"].items() if key != "ignored"}
                    parts = []
                    with ZipFile(left) as a, ZipFile(right) as b:
                        for kind, names in changes.items():
                            for name in names:
                                label = html.escape(f"{kind}: {name}")
                                if kind in {"added", "removed"}:
                                    parts.append(f"<p><code>{label}</code></p>")
                                    continue
                                before = [a.read(item) for item in a.infolist() if item.filename == name]
                                after = [b.read(item) for item in b.infolist() if item.filename == name]
                                preview = render_diff(_office_member_diff(name, before, after))
                                parts.append(f"<details><summary><code>{label}</code></summary>{preview}</details>")
                    body = "".join(parts)
                elif status in {"changed", "added", "removed"} and not entry["reason"].startswith("could not compare"):
                    body = render_diff(self._review_diff(
                        left if status != "added" else None, right if status != "removed" else None, relative,
                    ))
                else:
                    body = f"<pre>{html.escape(entry['reason'])}</pre>"
                run_fragments.append(
                    f'<details class="run {status}"><summary>{html.escape(label)} <span class="badge">{status}</span> <span>{side}</span></summary>{body}</details>'
                )
            run_details = "".join(run_fragments)
            cards.append(
                f'<details class="change {overall}" open><summary><span class="badge">{overall}</span> '
                f'<code>{html.escape(relative)}</code> <small>({len(entries)} run(s))</small></summary>{run_details}</details>'
            )
        # "Close enough": packages whose only differences are configured incidental
        # fields (default: core.xml created/modified). Shown, but not counted as changes.
        for item in sorted(result["ignored_package_metadata"], key=lambda i: (i["path"], i["run"])):
            left, right = baseline / item["run"] / item["path"], candidate / item["run"] / item["path"]
            field_items = "".join(
                f"<li><code>{html.escape(member)}</code>: {', '.join(f'<code>{html.escape(f)}</code>' for f in names)}</li>"
                for member, names in item["fields"].items()
            )
            parts = []
            with ZipFile(left) as a, ZipFile(right) as b:
                for name in item["members"]:
                    before = [a.read(entry) for entry in a.infolist() if entry.filename == name]
                    after = [b.read(entry) for entry in b.infolist() if entry.filename == name]
                    parts.append(f"<details><summary><code>{html.escape(name)}</code></summary>"
                                 f"{render_diff(_office_member_diff(name, before, after))}</details>")
            cards.append(
                '<details class="change close-enough"><summary><span class="badge">CLOSE ENOUGH</span> '
                f'<code>{html.escape(item["path"])}</code> <small>{html.escape(item["run"])}: only configured '
                'fields differ; not counted as a change</small></summary>'
                f'<p>Fields shown but not counted:</p><ul>{field_items}</ul>{"".join(parts)}</details>'
            )
        diagnostics = ""
        warning_html = ""
        warning = self.review_warning(baseline, candidate)
        if warning:
            message, items = warning
            warning_html = (f'<div class="warning" role="alert"><strong>{html.escape(message)}</strong><ul>'
                           + "".join(f"<li><code>{html.escape(item)}</code></li>" for item in items) + "</ul></div>")
        for label, value in (
            ("Runs", result["run_changes"] if any(result["run_changes"].values()) else {}),
            ("Provenance changes", result["provenance"]),
            ("Equivalent Office packages with different ZIP metadata", result["equivalent_packages"]),
        ):
            if value:
                details = html.escape(json.dumps(value, indent=2, ensure_ascii=False))
                diagnostics += f"<details><summary>{label}</summary><pre>{details}</pre></details>"
        diff_js = (self.diff_assets_dir / "diff2html.min.js").read_text(encoding="utf-8")
        diff_css = (self.diff_assets_dir / "diff2html.min.css").read_text(encoding="utf-8")
        diff_json = json.dumps(diff_payload, ensure_ascii=False).replace("<", "\\u003c")
        content = f'''<!doctype html>
    <html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>Notebook baseline review</title>
    <style>
    {diff_css}
    body{{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#18212b}}
    h1{{margin-bottom:.25rem}} .meta{{color:#52606d;margin:0 0 1.2rem}} .counts{{display:flex;gap:.6rem;flex-wrap:wrap;margin:1rem 0 1.5rem}}
    .pill,.badge{{padding:.15rem .55rem;border-radius:1rem;background:#eef2f6}} .removed .badge{{background:#ffe1df}} .added .badge{{background:#dff5e5}} .changed .badge{{background:#fff0c2}}
    details.change{{border:1px solid #d6dde5;border-radius:6px;margin:.5rem 0;overflow:hidden}} summary{{cursor:pointer;padding:.65rem .8rem;background:#f7f9fb}}
    .close-enough .badge{{background:#dff5e5;color:#137333}}
    .warning{{border:3px solid #b42318;background:#fee4e2;color:#7a271a;padding:.8rem 1rem;margin:1rem 0;border-radius:6px}}
    .warning strong{{font-size:1.1em}}
    .run.removed .badge{{background:#ffe1df}} .run.added .badge{{background:#dff5e5}} .run.changed .badge{{background:#fff0c2}}
    details.run{{margin-left:1rem;border-top:1px solid #e2e7ec}} details.run summary{{background:white;font-size:.92rem}}
    summary code{{overflow-wrap:anywhere}} pre{{white-space:pre-wrap;overflow-wrap:anywhere;max-height:32rem;overflow:auto;padding:.8rem;margin:0;font:12px/1.45 ui-monospace,monospace;background:#fbfcfd}}
    .diff2html{{max-height:36rem;max-width:100%;overflow:auto;min-width:0}} .d2h-wrapper{{font-size:12px;max-width:100%;overflow-wrap:anywhere}}
    .d2h-file-wrapper{{max-width:100%;overflow:hidden}} .d2h-diff-table{{width:100%}}
    .d2h-code-linenumber,.d2h-code-side-linenumber{{position:static!important;vertical-align:top}}
    .d2h-code-line,.d2h-code-side-line{{display:block!important;padding:0 .5em!important;width:auto!important;white-space:normal!important}}
    .d2h-code-line-ctn{{display:inline!important;white-space:pre-wrap!important;overflow-wrap:anywhere;word-break:break-word}}
    .image-compare{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:1rem;padding:.8rem}}
    .image-compare figure{{margin:0;min-width:0}} .image-compare figcaption{{font-weight:600;margin-bottom:.35rem}}
    .image-compare img{{display:block;width:100%;height:auto;border:1px solid #d6dde5;background:white}}
    .format-toggle{{display:flex;gap:1rem;flex-wrap:wrap;align-items:center;margin:0 0 1rem}} .format-toggle input{{width:auto;margin:0 .25rem 0 0}}
    input{{padding:.55rem;width:min(100%,32rem);margin:.3rem 0 1rem}} .empty{{padding:1rem;background:#eef8f0}}
    </style>
    <h1>Notebook baseline review</h1>
    <p class="meta"><strong>Baseline:</strong> {html.escape(str(baseline))}<br><strong>Candidate:</strong> {html.escape(str(candidate))}</p>
    {warning_html}
    <div class="counts"><span class="pill">{total} run/file changes</span><span class="pill">{counts['removed']} removed</span><span class="pill">{counts['added']} added</span><span class="pill">{counts['changed']} changed</span><span class="pill">{len(result["ignored_package_metadata"])} CLOSE ENOUGH metadata difference(s)</span></div>
    {diagnostics}
    <label for="filter">Filter changes by run, path, or status</label><br><input id="filter" type="search" placeholder="e.g. SCHEMAS.md or removed">
    <div class="format-toggle"><span>View diffs:</span>
      <label><input type="radio" name="format" value="line-by-line" checked> Line-by-line</label>
      <label><input type="radio" name="format" value="side-by-side"> Side-by-side</label></div>
    <main id="changes">{''.join(cards) if cards else '<p class="empty">No normalized differences.</p>'}</main>
    <script>{diff_js}</script>
    <script>const diffs={diff_json};
    function renderDiffs(format){{Object.entries(diffs).forEach(([id,diff])=>{{const target=document.getElementById(id);if(target)target.innerHTML=Diff2Html.html(diff,{{drawFileList:false,matching:'lines',outputFormat:format,colorScheme:'light'}});}});}}
    renderDiffs('line-by-line');
    document.querySelectorAll('input[name="format"]').forEach(radio=>radio.addEventListener('change',e=>renderDiffs(e.target.value)));
    document.getElementById('filter').addEventListener('input',e=>{{const q=e.target.value.toLowerCase();document.querySelectorAll('.change').forEach(x=>x.hidden=!x.innerText.toLowerCase().includes(q));}});</script>
    </html>'''
        output.write_text(content, encoding="utf-8")
        return {"html": str(output), "run_file_changes": total, **counts}


    def _baseline_root(self) -> Path:
        return self.baseline_root


    def _default_current(self) -> Path:
        return self._baseline_root() / "accepted"


    def _set_link(self, name: str, target: Path) -> Path:
        """Atomically point a local baseline alias at a completed capture."""
        root = self._baseline_root()
        root.mkdir(parents=True, exist_ok=True)
        link = root / name
        resolved_target = target.expanduser().resolve()
        if not resolved_target.is_dir():
            raise FileNotFoundError(f"Baseline run does not exist: {resolved_target}")
        temporary = root / f".{name.lstrip('.')}-new-{os.getpid()}"
        if temporary.exists() or temporary.is_symlink():
            temporary.unlink()
        os.symlink(os.path.relpath(resolved_target, root), temporary)
        os.replace(temporary, link)
        return link


    def accept(self, run: Path | None = None) -> dict:
        """Promote a completed run to accepted without executing another run."""
        root = self._baseline_root().resolve()
        latest = root / "latest"
        selected = run.expanduser().resolve() if run is not None else latest.resolve()
        if not selected.is_relative_to(root):
            raise ValueError(f"Refusing to accept a capture outside {root}: {selected}")
        # A completed capture must carry its manifest and both report runs.
        self.verify(selected, complete=True)
        link = self._set_link("accepted", selected)
        # Append-only audit trail of acceptances (idea from NoviElectionResults2026).
        record = {
            "accepted_at": datetime.now(timezone.utc).isoformat(),
            "capture": selected.name,
            "path": selected.relative_to(root).as_posix(),
            "manifest_sha256": self.sha256(selected / "manifest.json"),
        }
        with (root / "acceptance.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")
        return {"accepted": str(selected), "accepted_link": str(link)}


    def repeat(self,
        baseline: Path,
        destination: Path,
        kernel_name: str,
        *,
        include_html: bool = False,
        input_dir: Path | None = None,
    ) -> dict:
        if input_dir is not None:
            self.configure_input_dir(input_dir)
        self.capture(destination, kernel_name)
        result = self.compare(baseline, destination)
        (destination / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
        self._set_link("latest", destination)
        if include_html:
            result["html"] = self.html_report(baseline, destination, destination / "review.html", result=result)
        return result


    def cleanup(self, *, dry_run: bool = True, keep: int = 5, protect: tuple[Path, ...] = ()) -> dict:
        """Remove older capture directories while preserving aliases and newest captures.

        A capture is a directory that holds a ``manifest.json``; its contents are never read, so
        an old or damaged capture cannot make cleanup fail. Captures are ordered by the manifest
        file's modification time. ``protect`` names captures that must survive (anything the user
        named on the command line), and the result adds ``kept_because`` (every reason) and, when
        there are any, ``without_manifest``: directories that are not captures and are left alone.
        Hidden directories (a capture in progress) are neither counted nor listed.
        """
        if keep < 0:
            raise ValueError("keep must be non-negative")
        root = self._baseline_root().resolve()
        if not root.exists():
            return {"dry_run": dry_run, "kept": [], "removed": []}
        links = {name: (root / name).resolve() for name in ("accepted", "latest") if (root / name).is_symlink()}
        captures, without_manifest = [], []
        for path in root.iterdir():
            if path.is_symlink() or not path.is_dir() or path.name.startswith("."):
                continue
            manifest = path / "manifest.json"
            if manifest.is_file():
                captures.append((manifest.stat().st_mtime, path))
            else:
                without_manifest.append(str(path))
        captures.sort(key=lambda item: (item[0], item[1].name), reverse=True)
        named = {Path(path).resolve() for path in protect}
        newest = {path for _, path in captures[:keep]}
        protected = {*links.values(), *newest, *named}
        kept = [path for _, path in captures if any(target.is_relative_to(path) for target in protected)]
        kept_because = {}
        for path in kept:
            reasons = []
            if any(target.is_relative_to(path) for target in named):
                reasons.append("named on the command line")
            if linked := [name for name, target in links.items() if target.is_relative_to(path)]:
                reasons.append("target of the " + " and ".join(linked) + " link" + ("s" if len(linked) > 1 else ""))
            if path in newest:
                reasons.append(f"one of the newest {keep}")
            kept_because[str(path)] = "; ".join(reasons)
        removed = [path for _, path in captures if path not in kept]
        if not dry_run:
            for path in removed:
                shutil.rmtree(path)
        result = {"dry_run": dry_run, "kept": list(map(str, kept)), "removed": list(map(str, removed)),
                  "kept_because": kept_because}
        if without_manifest:
            result["without_manifest"] = sorted(without_manifest)
        return result
