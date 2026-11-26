"""Shared command-line and comparison logic for notebook baseline adapters."""

from __future__ import annotations

import argparse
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
import webbrowser
import difflib
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import NotRequired, TypedDict
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import papermill as pm
import jupytext


OFFICE_SUFFIXES = {".docx", ".pptx"}
CORE_PROPERTIES = "docProps/core.xml"
IGNORED_CORE_FIELDS = {"{http://purl.org/dc/terms/}created", "{http://purl.org/dc/terms/}modified"}


class ReviewEntry(TypedDict):
    mode: str
    status: str
    reason: str
    members: NotRequired[dict[str, list[str]]]
    ignored_members: NotRequired[list[str]]


def _normalized_member(name: str, data: bytes) -> bytes:
    if name != CORE_PROPERTIES:
        return data
    root = ET.fromstring(data)
    for element in root:
        if element.tag in IGNORED_CORE_FIELDS:
            element.text = None
    return ET.canonicalize(ET.tostring(root, encoding="unicode")).encode()


def _office_members(path: Path) -> dict[str, Counter[bytes]]:
    members: dict[str, Counter[bytes]] = {}
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            members.setdefault(entry.filename, Counter())[archive.read(entry)] += 1
    return members


def _office_changes(left: Path, right: Path) -> dict[str, list[str]]:
    a, b = _office_members(left), _office_members(right)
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
                counts[_normalized_member(name, data)] += count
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
    def copy_ignore(self): ...

    @property
    @abstractmethod
    def run_modes(self) -> dict: ...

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

    @classmethod
    def main(cls) -> None:
        """Entry point shared by project adapters and callable from Poetry."""
        cls()._cli()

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
                if path.name == "source_manifest.tsv":
                    # Redaction changes file byte counts and hashes; still require
                    # matching sources, types, and parsed row counts.
                    fields = [field for field in fields if field not in {"bytes", "sha256"}]
                    rows = [{key: value for key, value in row.items() if key in fields} for row in rows]
                stable_rows = [tuple(sorted(row.items())) for row in rows]
                return (tuple(fields), tuple(sorted(stable_rows)))
        if path.name == "run_manifest.json":
            value = json.loads(path.read_text(encoding="utf-8"))
            value.pop("executed_at_utc", None)
            # Source identity is expected to change as a phase changes code. Each
            # run still retains its full hashes; content comparison checks all
            # other manifest fields and compares the actual report artifacts.
            value.pop("code_sha256", None)
            # Input identity is retained in the manifest for provenance, while
            # output equality is about report content, not source fingerprints.
            value.pop("input_files_sha256", None)
            return value
        return path.read_bytes()


    def compare(self, baseline: Path, candidate: Path) -> dict:
        """Compare captured outputs, preserving a path-level list of discrepancies."""
        baseline = baseline.expanduser().resolve()
        candidate = candidate.expanduser().resolve()
        expected = json.loads((baseline / "manifest.json").read_text(encoding="utf-8"))
        actual = json.loads((candidate / "manifest.json").read_text(encoding="utf-8"))
        entries = []
        ignored = []
        equivalent = []
        left_modes, right_modes = set(expected["runs"]), set(actual["runs"])
        mode_changes = {"added": sorted(right_modes - left_modes), "removed": sorted(left_modes - right_modes)}
        for mode in sorted(left_modes | right_modes):
            left, right = baseline / mode, candidate / mode
            left_files = self._review_files(left) if mode in left_modes else set()
            right_files = self._review_files(right) if mode in right_modes else set()
            for name in sorted(left_files | right_files):
                entry = {"mode": mode, "path": name}
                a, b = left / name, right / name
                if name not in left_files:
                    entries.append({**entry, "status": "added", "reason": "missing from baseline"})
                elif name not in right_files:
                    entries.append({**entry, "status": "removed", "reason": "missing from candidate"})
                else:
                    try:
                        if a.suffix.lower() in OFFICE_SUFFIXES:
                            if a.read_bytes() == b.read_bytes():
                                continue
                            changes = _office_changes(a, b)
                            if changes["ignored"]:
                                ignored.append({**entry, "members": changes["ignored"]})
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
        differences = [f"{item['mode']}/{item['path']}: {item['reason']}" for item in entries]
        if any(mode_changes.values()):
            differences.insert(0, "manifest.json: run modes differ")
        provenance = {
            key: {"baseline": expected.get(key), "candidate": actual.get(key)}
            for key in ("source", "source_sha256", "git", "python", "papermill", "kernel_name", "software", "inputs")
            if expected.get(key) != actual.get(key)
        }
        return {
            "equal": not differences, "difference_count": len(differences), "differences": differences,
            "entries": entries, "mode_changes": mode_changes, "ignored_package_metadata": ignored,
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
                and not set(path.relative_to(self.code_dir).parts).intersection(
                    {".git", ".venv", "__pycache__", ".pytest_cache", "tmp", ".notebook-baselines"}
                )
            },
        }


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
        with tempfile.TemporaryDirectory(
            prefix=".notebook-papermill-", dir=destination.parent
        ) as temp:
            temp_root = Path(temp)
            snapshot = temp_root / "baseline"
            snapshot.mkdir()
            records = {}
            source_records = [
                {
                    "source": str(source.relative_to(self.code_dir)),
                    "source_sha256": self.sha256(source),
                    "notebook_name": name,
                }
                for source, name in self.notebook_sources
            ]
            for label, mode_config in self.run_modes.items():
                run_dir = temp_root / label
                run_dir.mkdir()
                mirror = self.make_mirror(temp_root / f"{label}-workspace")
                executed_notebooks = []
                for notebook_source, notebook_name in self.notebook_sources:
                    notebook_path = mirror / "code" / notebook_name
                    notebook_path.parent.mkdir(parents=True, exist_ok=True)
                    jupytext.write(jupytext.read(str(notebook_source)), str(notebook_path), fmt="ipynb")
                    executed = temp_root / f"{label}-executed" / notebook_name
                    executed.parent.mkdir(parents=True, exist_ok=True)
                    pythonpath_key = "PYTHONPATH"
                    prior_pythonpath = os.environ.get(pythonpath_key)
                    prior_values = {key: os.environ.get(key) for key in mode_config.get("environment", {})}
                    os.environ.update({str(key): str(value) for key, value in mode_config.get("environment", {}).items()})
                    os.environ[pythonpath_key] = str(mirror / "code") + (
                        os.pathsep + prior_pythonpath if prior_pythonpath else ""
                    )
                    parameters = dict(mode_config.get("parameters", {}))
                    parameters["TEMPLATE_NOTEBOOK_PATH"] = str(notebook_path)
                    try:
                        pm.execute_notebook(
                            str(notebook_path),
                            str(executed),
                            kernel_name=kernel_name,
                            parameters=parameters,
                            cwd=str(mirror / "code"),
                            log_output=True,
                        )
                    finally:
                        for key, prior_value in prior_values.items():
                            if prior_value is None:
                                os.environ.pop(key, None)
                            else:
                                os.environ[key] = prior_value
                        if prior_pythonpath is None:
                            os.environ.pop(pythonpath_key, None)
                        else:
                            os.environ[pythonpath_key] = prior_pythonpath

                    # Keep both executed notebooks; their report artifacts share
                    # the clean mirror export tree and are copied after both runs.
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
                    notebook_relative = Path("notebooks") / notebook_name
                    captured_notebook = run_dir / notebook_relative
                    captured_notebook.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(executed, captured_notebook)
                    executed_notebooks.append(notebook_relative.as_posix())
                shutil.copytree(self.exports_directory(mirror), run_dir / "exports")
                shutil.copytree(run_dir, snapshot / label)
                records[label] = {
                    "executed_notebooks": executed_notebooks,
                    "exports_directory": "exports",
                    "artifact_sha256": {
                        str(path.relative_to(run_dir)): self.sha256(path)
                        for path in sorted(run_dir.rglob("*"))
                        if path.is_file()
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
                "inputs": {str(path.relative_to(self.base_dir)): self.sha256(path) for path in self.source_inputs},
                "runs": records,
            }
            (snapshot / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
            # Publish only after both runs complete; baseline replacement is never automatic.
            if destination.exists():
                raise FileExistsError(f"Refusing to replace existing baseline: {destination}")
            snapshot.rename(destination)


    def verify(self, destination: Path) -> dict:
        """Validate configured notebook executions, capture metadata, and required exports."""
        destination = destination.expanduser().resolve()
        manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
        expected_modes = self.run_modes
        if set(manifest.get("runs", {})) != set(expected_modes):
            raise RuntimeError(f"Expected configured run modes, found {sorted(manifest.get('runs', {}))}")
        verified = {}
        for mode, mode_config in expected_modes.items():
            run = destination / mode
            run_record = manifest["runs"][mode]
            notebook_paths = run_record.get("executed_notebooks")
            if notebook_paths is None:
                notebook_paths = [run_record.get("executed_notebook", "executed.ipynb")]
            if not notebook_paths:
                raise RuntimeError(f"{mode}: capture does not list an executed notebook")
            notebook_parameters = []
            for notebook_relative in notebook_paths:
                notebook_path = run / notebook_relative
                if not notebook_path.is_file():
                    raise RuntimeError(f"{mode}: executed notebook is missing: {notebook_relative}")
                notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
                parameters = notebook.get("metadata", {}).get("papermill", {}).get("parameters", {})
                notebook_parameters.append(parameters)
                expected_parameters = mode_config.get("parameters", {})
                if any(parameters.get(key) != value for key, value in expected_parameters.items()):
                    raise RuntimeError(
                        f"{mode}/{notebook_relative}: Papermill parameters recorded as {parameters!r}; "
                        f"expected {expected_parameters!r}"
                    )
                errors = [
                    cell.get("id", f"cell-{index}")
                    for index, cell in enumerate(notebook.get("cells", []))
                    if any(output.get("output_type") == "error" for output in cell.get("outputs", []))
                ]
                if errors:
                    raise RuntimeError(
                        f"{mode}/{notebook_relative}: notebook has error outputs in {', '.join(errors)}"
                    )
            exports = run / "exports"
            missing = [name for name in self.required_exports if not (exports / name).is_file()]
            if missing:
                raise RuntimeError(f"{mode}: required exports missing: {', '.join(missing)}")
            verified[mode] = {
                "executed_notebooks": notebook_paths,
                **self.verification_summary(notebook_parameters[-1]),
                "error_outputs": 0,
                "export_files": sum(path.is_file() for path in exports.rglob("*")),
            }
        return {"verified": True, "modes": verified}


    def self_test(self, baseline: Path) -> dict:
        """Prove the comparator rejects a changed report in a disposable copy."""
        with tempfile.TemporaryDirectory(prefix="notebook-baseline-self-test-") as temp:
            mutated = Path(temp) / "mutated"
            shutil.copytree(baseline, mutated)
            report = mutated / self.self_test_report
            report.write_bytes(report.read_bytes() + b"\nIntentional comparator self-test mutation.\n")
            result = self.compare(baseline, mutated)
            expected = f"{self.self_test_report.as_posix()}: differs"
            if expected not in result["differences"]:
                raise RuntimeError(f"Comparator failed to detect intentional mutation: {result}")
            return {"self_test_passed": True, "detected_difference": expected}


    def _review_files(self, run: Path) -> set[str]:
        linked_images = self.linked_report_images(run)
        return {
            str(path.relative_to(run))
            for path in run.rglob("*")
            if path.is_file()
            and path.suffix.lower() != ".ipynb"
            and not self.ignore_png_copy(str(path.relative_to(run)), linked_images)
        }


    def _review_diff(self, left: Path, right: Path, relative: str) -> str:
        """Return a compact, format-aware preview of an already-normalized diff."""
        suffix = Path(relative).suffix.lower()
        if suffix in {".md", ".txt", ".sql", ".csv", ".tsv", ".json"}:
            def lines(path: Path) -> list[str]:
                if suffix == ".tsv":
                    with path.open(encoding="utf-8-sig", newline="") as stream:
                        reader = csv.reader(stream, delimiter="\t")
                        rows = list(reader)
                    return (["\t".join(rows[0])] if rows else []) + [
                        "\t".join(row) for row in sorted(rows[1:])
                    ]
                if suffix == ".csv":
                    with path.open(encoding="utf-8-sig", newline="") as stream:
                        rows = list(csv.reader(stream))
                    return ([",".join(rows[0])] if rows else []) + [
                        ",".join(row) for row in sorted(rows[1:])
                    ]
                if suffix == ".json":
                    try:
                        return json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=2, sort_keys=True).splitlines()
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        pass
                return path.read_text(encoding="utf-8", errors="replace").splitlines()

            diff = list(difflib.unified_diff(
                lines(left), lines(right), fromfile=relative,
                tofile=relative, lineterm="", n=2,
            ))
            return "\n".join(diff) or "No textual preview available; normalized comparison found a difference."
        if suffix == ".png":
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

    def html_report(self, baseline: Path, candidate: Path, output: Path, *, result: dict | None = None) -> dict:
        """Render the same comparison used by the command line."""
        baseline, candidate, output = (p.expanduser().resolve() for p in (baseline, candidate, output))
        if result is None:
            result = self.compare(baseline, candidate)
        grouped: dict[str, dict[str, ReviewEntry]] = {}
        counts = dict.fromkeys(("added", "removed", "changed"), 0)
        for entry in result["entries"]:
            counts[entry["status"]] += 1
            grouped.setdefault(entry["path"], {})[entry["mode"]] = entry.copy()
        for entry in result["ignored_package_metadata"]:
            mode_entries = grouped.setdefault(entry["path"], {})
            mode_entry = mode_entries.setdefault(
                entry["mode"], {"mode": entry["mode"], "status": "ignored", "reason": "timestamp fields differ"},
            )
            mode_entry["ignored_members"] = entry["members"]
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

        for relative, mode_entries in sorted(grouped.items()):
            entries = list(mode_entries.values())
            suffix = Path(relative).suffix.lower()
            statuses = {entry["status"] for entry in entries}
            overall = next(iter(statuses)) if len(statuses) == 1 else "changed"
            mode_fragments = []
            for entry in entries:
                mode, status = entry["mode"], entry["status"]
                left, right = baseline / mode / relative, candidate / mode / relative
                if suffix == ".png" and not entry["reason"].startswith("could not compare"):
                    body = self._image_compare_html(
                        left if status != "added" else None, right if status != "removed" else None,
                    )
                elif "members" in entry or "ignored_members" in entry:
                    changes = {key: names for key, names in entry.get("members", {}).items() if key != "ignored"}
                    if "ignored_members" in entry:
                        changes["ignored timestamp fields"] = entry["ignored_members"]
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
                elif status == "changed" and not entry["reason"].startswith("could not compare"):
                    body = render_diff(self._review_diff(left, right, relative))
                else:
                    body = f"<pre>{html.escape(entry['reason'])}</pre>"
                mode_fragments.append(
                    f'<details class="mode"><summary>{html.escape(mode)} <span class="badge">{status}</span></summary>{body}</details>'
                )
            mode_details = "".join(mode_fragments)
            cards.append(
                f'<details class="change {overall}" open><summary><span class="badge">{overall}</span> '
                f'<code>{html.escape(relative)}</code> <small>({len(entries)} mode(s))</small></summary>{mode_details}</details>'
            )
        diagnostics = ""
        for label, value in (
            ("Run modes", result["mode_changes"] if any(result["mode_changes"].values()) else {}),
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
    details.mode{{margin-left:1rem;border-top:1px solid #e2e7ec}} details.mode summary{{background:white;font-size:.92rem}}
    summary code{{overflow-wrap:anywhere}} pre{{white-space:pre-wrap;overflow-wrap:anywhere;max-height:32rem;overflow:auto;padding:.8rem;margin:0;font:12px/1.45 ui-monospace,monospace;background:#fbfcfd}}
    .diff2html{{max-height:36rem;max-width:100%;overflow:auto;min-width:0}} .d2h-wrapper{{font-size:12px;max-width:100%;overflow-wrap:anywhere}}
    .d2h-file-wrapper{{max-width:100%;overflow:hidden}} .d2h-diff-table{{width:100%}}
    .d2h-code-linenumber,.d2h-code-side-linenumber{{position:static!important;vertical-align:top}}
    .d2h-code-line,.d2h-code-side-line{{display:block!important;padding:0 .5em!important;width:auto!important;white-space:normal!important}}
    .d2h-code-line-ctn{{display:inline!important;white-space:pre-wrap!important;overflow-wrap:anywhere;word-break:break-word}}
    .image-compare{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:1rem;padding:.8rem}}
    .image-compare figure{{margin:0;min-width:0}} .image-compare figcaption{{font-weight:600;margin-bottom:.35rem}}
    .image-compare img{{display:block;width:100%;height:auto;border:1px solid #d6dde5;background:white}}
    input{{padding:.55rem;width:min(100%,32rem);margin:.3rem 0 1rem}} .empty{{padding:1rem;background:#eef8f0}}
    </style>
    <h1>Notebook baseline review</h1>
    <p class="meta"><strong>Baseline:</strong> {html.escape(str(baseline))}<br><strong>Candidate:</strong> {html.escape(str(candidate))}</p>
    <div class="counts"><span class="pill">{total} mode/file changes</span><span class="pill">{counts['removed']} removed</span><span class="pill">{counts['added']} added</span><span class="pill">{counts['changed']} changed</span></div>
    {diagnostics}
    <label for="filter">Filter changes by mode, path, or status</label><br><input id="filter" type="search" placeholder="e.g. SCHEMAS.md or removed">
    <main id="changes">{''.join(cards) if cards else '<p class="empty">No normalized differences.</p>'}</main>
    <script>{diff_js}</script>
    <script>const diffs={diff_json};Object.entries(diffs).forEach(([id,diff])=>{{const target=document.getElementById(id);if(target)target.innerHTML=Diff2Html.html(diff,{{drawFileList:false,matching:'lines',outputFormat:'line-by-line',colorScheme:'light'}});}});document.getElementById('filter').addEventListener('input',e=>{{const q=e.target.value.toLowerCase();document.querySelectorAll('.change').forEach(x=>x.hidden=!x.innerText.toLowerCase().includes(q));}});</script>
    </html>'''
        output.write_text(content, encoding="utf-8")
        return {"html": str(output), "mode_file_changes": total, **counts}


    def _baseline_root(self) -> Path:
        return self.baseline_root


    def _default_current(self) -> Path:
        root = self._baseline_root()
        current = root / ".current"
        # Support the pre-workflow symlink until the first explicit acceptance
        # creates the new hidden .current link.
        return current if current.exists() else root / "current"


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
        """Promote a completed run to .current without executing another run."""
        root = self._baseline_root().resolve()
        latest = root / ".latest"
        selected = run.expanduser().resolve() if run is not None else latest.resolve()
        if not selected.is_relative_to(root):
            raise ValueError(f"Refusing to accept a capture outside {root}: {selected}")
        # A completed capture must carry its manifest and both report modes.
        self.verify(selected)
        link = self._set_link(".current", selected)
        return {"accepted": str(selected), "current_link": str(link)}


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
        self._set_link(".latest", destination)
        if include_html:
            result["html"] = self.html_report(baseline, destination, destination / "review.html", result=result)
        return result


    def cleanup(self, *, dry_run: bool = False, keep: int = 5) -> dict:
        """Remove older capture directories while preserving aliases and newest captures."""
        if keep < 0:
            raise ValueError("keep must be non-negative")
        root = self._baseline_root().resolve()
        if not root.exists():
            return {"dry_run": dry_run, "kept": [], "removed": []}
        protected = {
            (root / name).resolve()
            for name in (".current", ".latest", "current")
            if (root / name).is_symlink()
        }
        captures = []
        # Read and validate all manifests before making any deletion.
        for path in root.iterdir():
            if path.is_symlink() or not path.is_dir():
                continue
            manifest = path / "manifest.json"
            if not manifest.is_file():
                continue
            metadata = json.loads(manifest.read_text(encoding="utf-8"))
            captured = datetime.fromisoformat(metadata["captured_at_utc"])
            if captured.tzinfo is None:
                raise ValueError(f"Capture timestamp has no timezone: {manifest}")
            captures.append((captured, path))
        captures.sort(key=lambda item: (item[0], item[1].name), reverse=True)
        protected.update(path for _, path in captures[:keep])
        kept = [path for _, path in captures if any(target.is_relative_to(path) for target in protected)]
        removed = [path for _, path in captures if path not in kept]
        if not dry_run:
            for path in removed:
                shutil.rmtree(path)
        return {"dry_run": dry_run, "kept": list(map(str, kept)), "removed": list(map(str, removed))}

    def _cli(self) -> None:
        parser = argparse.ArgumentParser(description=__doc__)
        subparsers = parser.add_subparsers(dest="command", required=True)
        cleanup_parser = subparsers.add_parser("cleanup", help="Keep the newest five captures and alias targets; delete older captures")
        cleanup_parser.add_argument("--dry-run", action="store_true", help="List captures without deleting")
        cleanup_parser.add_argument("--keep", type=int, default=5, help="Number of newest captures to retain (default: 5)")
        capture_parser = subparsers.add_parser("capture", help="Capture an immutable baseline")
        capture_parser.add_argument("destination", type=Path, help="New, non-existing baseline directory")
        capture_parser.add_argument("--input-dir", type=Path, help="Alternative project data root to capture")
        repeat_parser = subparsers.add_parser("repeat", help="Run configured notebooks and compare to a baseline")
        repeat_parser.add_argument(
            "paths", nargs="*", type=Path,
            help="No paths: compare current to a timestamped run; one path: output directory; two: baseline and output",
        )
        repeat_parser.add_argument("--html", action="store_true", help="Also generate a local HTML diff overview")
        repeat_parser.add_argument("--input-dir", type=Path, help="Alternative project data root for this run")
        repeat_parser.add_argument(
            "--accept", nargs="?", const="", metavar="RUN",
            help="Promote RUN (or .latest when omitted) to .current; do not execute a run",
        )
        compare_parser = subparsers.add_parser("compare", help="Compare two existing captures")
        compare_parser.add_argument("baseline", type=Path)
        compare_parser.add_argument("candidate", type=Path)
        verify_parser = subparsers.add_parser("verify", help="Validate captured notebook executions and exports")
        verify_parser.add_argument("capture", type=Path)
        self_test_parser = subparsers.add_parser("self-test", help="Prove the comparator catches a changed report")
        self_test_parser.add_argument("baseline", type=Path)
        html_parser = subparsers.add_parser("html", help="Generate a local HTML overview of capture differences")
        html_parser.add_argument("baseline", type=Path)
        html_parser.add_argument("candidate", type=Path)
        html_parser.add_argument("--output", type=Path, help="Output HTML path (default: candidate/review.html)")
        parser.add_argument(
            "--kernel-name",
            default=os.environ.get(self.kernel_env_var, self.default_kernel_name),
            help=f"Jupyter kernel to use (default: {self.default_kernel_name}; override with {self.kernel_env_var})",
        )
        args = parser.parse_args()
        if args.command == "cleanup":
            print(json.dumps(self.cleanup(dry_run=args.dry_run, keep=args.keep), indent=2))
        elif args.command == "capture":
            if args.input_dir is not None:
                self.configure_input_dir(args.input_dir)
            self.capture(args.destination, args.kernel_name)
        elif args.command == "repeat":
            if args.accept is not None:
                if args.paths or args.html or args.input_dir:
                    parser.error("--accept cannot be combined with run paths or --input-dir")
                result = self.accept(Path(args.accept) if args.accept else None)
                print(json.dumps(result, indent=2))
                return
            if len(args.paths) > 2:
                parser.error("repeat accepts at most two paths")
            if len(args.paths) == 2:
                baseline, destination = args.paths
            elif len(args.paths) == 1:
                baseline, destination = self._default_current(), args.paths[0]
            else:
                baseline = self._default_current()
                timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                destination = self._baseline_root() / timestamp
            result = self.repeat(
                baseline, destination, args.kernel_name,
                include_html=args.html, input_dir=args.input_dir,
            )
            print(json.dumps(result, indent=2))
            if args.html and result.get("html"):
                review_path = Path(result["html"]["html"]).resolve()
                print(f"Review HTML: {review_path}")
                webbrowser.open_new_tab(review_path.as_uri())
            if not result["equal"]:
                raise SystemExit(1)
        elif args.command == "compare":
            result = self.compare(args.baseline, args.candidate)
            print(json.dumps(result, indent=2))
            if not result["equal"]:
                raise SystemExit(1)
        elif args.command == "verify":
            print(json.dumps(self.verify(args.capture), indent=2))
        elif args.command == "html":
            output = args.output or args.candidate / "review.html"
            print(json.dumps(self.html_report(args.baseline, args.candidate, output), indent=2))
        else:
            print(json.dumps(self.self_test(args.baseline), indent=2))
