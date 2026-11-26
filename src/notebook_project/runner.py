"""Materialize tracked sources, execute in an explicit kernel, then export."""
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
import jupytext
import nbformat
import papermill
from .config import RESERVED, load_report, relative_path
from .report_export import export_report


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def materialize(source: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(f"Refusing to replace notebook: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    notebook = jupytext.read(source)
    nbformat.validate(notebook)
    nbformat.write(notebook, destination)


def source_files(root: Path) -> list[Path]:
    files = [root / name for name in ("pyproject.toml", "poetry.lock", "jupytext.toml", "README.md", "AGENTS.md") if (root / name).is_file()]
    for directory in ("src", "notebooks", "config"):
        files.extend(path for path in (root / directory).rglob("*")
                     if path.is_file() and path.suffix in {".py", ".toml", ".js", ".css"} and "__pycache__" not in path.parts)
    return sorted(files)


@contextmanager
def environment(**values):
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update({key: str(value) for key, value in values.items()})
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def execute(project_root: Path, *, config: str = "config/reports.toml", report_id: str = "synthetic-voting",
            input_root: Path | None = None, output_root: Path | None = None,
            parameters: dict | None = None, timeout: int = 120) -> Path:
    root = project_root.resolve()
    report = load_report(root, config, report_id)
    inputs = (root / (input_root or report.input_root)).resolve()
    parent = (root / (output_root or Path(".runs"))).resolve()
    if timeout <= 0:
        raise ValueError("Cell timeout must be positive")
    overrides = parameters or {}
    if set(overrides) - set(report.parameters) or RESERVED.intersection(overrides):
        raise ValueError("Only declared report parameters may be overridden")
    effective = {**report.parameters, **overrides}
    for name in report.inputs:
        if not (inputs / name).is_file():
            raise FileNotFoundError(f"Required input is missing: {name} under {inputs}")
    if parent == inputs or parent.is_relative_to(inputs):
        raise ValueError("Output root must be outside the input snapshot")
    source = root / relative_path(report.source)
    files = source_files(root)
    config_path = (root / config).resolve()
    if not config_path.is_relative_to(root):
        raise ValueError("Report config must be inside the project root")
    if config_path not in files:
        files.append(config_path)
    input_hashes = {name: digest(inputs / name) for name in report.inputs}
    source_hashes = {str(path.relative_to(root)): digest(path) for path in files}
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:10]
    run = parent / run_id
    run.mkdir(parents=True, exist_ok=False)
    (run / ".active").write_text("Notebook execution in progress\n")
    for path in files:
        copy = run / "snapshot" / "source" / path.relative_to(root)
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, copy)
    for name in report.inputs:
        copy = run / "snapshot" / "inputs" / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(inputs / name, copy)
    if any(digest(run / "snapshot" / "inputs" / name) != value for name, value in input_hashes.items()):
        raise RuntimeError("Input changed while snapshotting; rerun from stable inputs")
    # Execute from preserved input bytes, not editable working input files.
    materialized = run / "materialized.ipynb"
    materialize(source, materialized)
    kernel_name = "report-" + uuid.uuid4().hex
    kernel_dir = run / "jupyter" / "kernels" / kernel_name
    kernel_dir.mkdir(parents=True)
    write_json(kernel_dir / "kernel.json", {
        "argv": [sys.executable, "-m", f"{__package__}.kernel", "-f", "{connection_file}"],
        "display_name": "Isolated project report kernel", "language": "python",
        "env": {"MPLCONFIGDIR": str(run / "matplotlib"), "MPLBACKEND": "Agg", "PYTHONDONTWRITEBYTECODE": "1", "IPYTHONDIR": str(run / "ipython")},
    })
    injected = {**effective, "PROJECT_ROOT": str(root), "INPUT_ROOT": str(run / "snapshot" / "inputs"),
                "OUTPUT_ROOT": str(run / "report"), "TEMPLATE_NOTEBOOK_PATH": str(materialized),
                "REPORT_CONFIG": str(config_path), "REPORT_ID": report.id}
    try:
        with environment(JUPYTER_PATH=str(run / "jupyter"), JUPYTER_RUNTIME_DIR=str(run / "runtime")):
            papermill.execute_notebook(str(materialized), str(run / "executed.ipynb"),
                                      parameters=injected, kernel_name=kernel_name, cwd=str(root),
                                      execution_timeout=timeout, start_timeout=60, progress_bar=False)
        export_report(run / "executed.ipynb", run / "report", report)
        if any(digest(root / name) != value for name, value in source_hashes.items()):
            raise RuntimeError("Source changed during execution; rerun from stable source")
        try:
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL).strip()
            dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=root, text=True))
        except subprocess.CalledProcessError:
            revision, dirty = None, True
        artifacts = {str(path.relative_to(run / "report")): digest(path) for path in sorted((run / "report").rglob("*")) if path.is_file()}
        write_json(run / "manifest.json", {
            "schema_version": 2, "kind": "run", "status": "complete", "run_id": run_id,
            "created_at": datetime.now(timezone.utc).isoformat(), "report_id": report.id,
            "report_config": str(config_path.relative_to(root)), "report_contract": asdict(report),
            "notebooks": {name: digest(run / name) for name in ("materialized.ipynb", "executed.ipynb")},
            "execution_parameters": injected,
            "comparison_policy": {"png": "pixels", "tsv": "ordered"},
            "parameters": effective, "inputs": input_hashes, "source": source_hashes,
            "git_revision": revision, "git_dirty": dirty, "lock_sha256": digest(root / "poetry.lock"),
            "python": sys.version, "packages": {dist.metadata["Name"]: dist.version for dist in importlib.metadata.distributions()},
            "pandoc": subprocess.check_output(["pandoc", "--version"], text=True).splitlines()[0],
            "execution": {"timeout_seconds": timeout, "kernel_executable": sys.executable, "offline_guard": True},
            "artifacts": artifacts,
        })
    except Exception as error:
        write_json(run / "failure.json", {"status": "failed", "error_type": type(error).__name__})
        print(f"Failed run retained at {run}", file=sys.stderr)
        raise
    finally:
        (run / ".active").unlink(missing_ok=True)
    return run
