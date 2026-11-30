"""Materialize tracked sources, execute in an explicit kernel, then export."""
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import asdict
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
import jupytext
import nbformat
import papermill
from .config import (RESERVED, expand_inputs, load_report, load_reports, location_base, output_directory,
                     relative_path)
from .git_provenance import git_state as read_git_state, warn_if_unclean
from .lockcheck import require_locked_environment
from .report_export import export_report
from .run_manifest import (COMPLETE, FAILED, FAILED_DIR, MIXED, file_digest, publish_files, read_manifest,
                           unlisted_files, write_manifest)


def digest(path: Path) -> str:
    return file_digest(path)


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# The kernel is not stored in the tracked .py (see jupytext.toml), so a fresh notebook names it
# here and JupyterLab opens it without asking which kernel to use.
KERNELSPEC = {"name": "python3", "display_name": "Python 3 (project environment)", "language": "python"}


def materialize(source: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(f"Refusing to replace notebook: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    notebook = jupytext.read(source)
    notebook.metadata.setdefault("kernelspec", dict(KERNELSPEC))
    nbformat.validate(notebook)
    nbformat.write(notebook, destination)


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
            parameters: dict | None = None, timeout: int = 120, skip_git: bool = False,
            check_lock: bool = True) -> Path:
    """Run one report and write its outputs to ``<output_root>/<report id>/``.

    Files are overwritten in place. ``manifest.json`` there records the run (parameters,
    Git state, input hashes, tool versions, produced files) and its status: ``complete``
    when the directory holds exactly this run's files, ``mixed`` when it also holds
    other files, ``failed`` when the run failed (the files are then from an earlier run).
    Provenance describes the state the run started from; nothing re-checks it afterwards.
    Unless ``check_lock`` is false, the run refuses to start when the installed packages
    differ from ``poetry.lock``.
    """
    root = project_root.resolve()
    environment_matches_lock = require_locked_environment(root) if check_lock else None  # fail before a long run
    report = load_report(root, config, report_id)
    location = input_root or report.input_root
    inputs = (location_base(root, location) / location).resolve()
    destination = output_directory(root, report, output_root)
    if timeout <= 0:
        raise ValueError("Cell timeout must be positive")
    overrides = parameters or {}
    if set(overrides) - set(report.parameters) or RESERVED.intersection(overrides):
        raise ValueError("Only declared report parameters may be overridden")
    effective = {**report.parameters, **overrides}
    input_files = expand_inputs(inputs, report.inputs)  # raises if a declared input is missing
    if destination == inputs or destination.is_relative_to(inputs) or inputs.is_relative_to(destination):
        raise ValueError("Output directory and input directory must not contain each other")
    config_path = (root / config).resolve()
    if not config_path.is_relative_to(root):
        raise ValueError("Report config must be inside the project root")
    git = read_git_state(root, skip=skip_git)
    warn_if_unclean(git, "run")
    input_hashes = {path.relative_to(inputs).as_posix(): digest(path) for path in input_files}
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:10]
    previous = read_manifest(destination)
    # Scratch space (generated notebook, executed notebook, kernel spec, the exporter's
    # output) is private to the run; only the report files are published.
    with tempfile.TemporaryDirectory(prefix="notebook-run-") as scratch_name:
        scratch = Path(scratch_name)
        materialized, executed, produced_dir = scratch / "materialized.ipynb", scratch / "executed.ipynb", scratch / "report"
        materialize(root / relative_path(report.source), materialized)
        kernel_name = "report-" + uuid.uuid4().hex
        kernel_dir = scratch / "jupyter" / "kernels" / kernel_name
        kernel_dir.mkdir(parents=True)
        write_json(kernel_dir / "kernel.json", {
            "argv": [sys.executable, "-m", f"{__package__}.kernel", "-f", "{connection_file}"],
            "display_name": "Isolated project report kernel", "language": "python",
            "env": {"MPLBACKEND": "Agg", "PYTHONDONTWRITEBYTECODE": "1"},
        })
        injected = {**effective, "PROJECT_ROOT": str(root), "INPUT_ROOT": str(inputs),
                    "OUTPUT_ROOT": str(produced_dir), "TEMPLATE_NOTEBOOK_PATH": str(materialized),
                    "REPORT_CONFIG": str(config_path), "REPORT_ID": report.id, "AUTOMATED_RUN": True}
        try:
            with environment(JUPYTER_PATH=str(scratch / "jupyter")):
                papermill.execute_notebook(str(materialized), str(executed),
                                          parameters=injected, kernel_name=kernel_name, cwd=str(root),
                                          execution_timeout=timeout, start_timeout=60, progress_bar=sys.stderr.isatty())
            export_report(executed, produced_dir, report)
        except Exception as error:
            _record_failure(destination, previous, run_id, error, executed)
            print(f"Run failed; details in {destination / FAILED_DIR}", file=sys.stderr)
            raise
        produced = publish_files(produced_dir, destination, previous)
    extras = unlisted_files(destination, produced)
    manifest = {
        "schema_version": 3, "kind": "run", "run_id": run_id, "created_at": datetime.now(timezone.utc).isoformat(),
        "status": MIXED if extras else COMPLETE, "report_id": report.id,
        "report_config": str(config_path.relative_to(root)), "report_contract": asdict(report),
        "execution_parameters": injected, "parameters": effective, "inputs": input_hashes, "git": git,
        "lock_sha256": digest(root / "poetry.lock") if (root / "poetry.lock").is_file() else None,
        "environment_matches_lock": environment_matches_lock, "python": sys.version,
        "pandoc": subprocess.check_output(["pandoc", "--version"], text=True).splitlines()[0],
        "execution": {"timeout_seconds": timeout, "kernel_executable": sys.executable, "offline_guard": True},
        "artifacts": produced,
    }
    if extras:
        manifest["mixed_reason"] = f"files this run did not produce: {', '.join(extras)}"
    write_manifest(destination, manifest)
    return destination


def _record_failure(destination: Path, previous: dict | None, run_id: str, error: Exception, executed: Path) -> None:
    """Keep what is needed to diagnose a failed run without touching the earlier files."""
    destination.mkdir(parents=True, exist_ok=True)
    failed = destination / FAILED_DIR
    shutil.rmtree(failed, ignore_errors=True)
    failed.mkdir()
    if executed.is_file():  # papermill writes it even when a cell fails
        shutil.copyfile(executed, failed / "executed.ipynb")
    failure = {"run_id": run_id, "error_type": type(error).__name__, "message": str(error),
               "at": datetime.now(timezone.utc).isoformat()}
    # A failed run changes nothing else: its manifest is the earlier run's, marked failed.
    write_manifest(destination, {**(previous or {"schema_version": 3, "kind": "run"}), "status": FAILED, "failure": failure})


def clean_exports(project_root: Path, *, config: str = "config/reports.toml", report_id: str | None = None) -> list[Path]:
    """Delete the output directories of every configured report (or just ``report_id``).

    Only ``<output_root>/<report id>/`` is removed, never the output root itself, so a
    shared exports directory keeps other projects' files.
    """
    root = project_root.resolve()
    reports = load_reports(root, config)
    if report_id is not None and report_id not in {r.id for r in reports}:
        raise ValueError(f"Unknown report: {report_id}")
    removed = []
    for report in reports:
        directory = output_directory(root, report)
        if (report_id in (None, report.id)) and directory.is_dir():
            shutil.rmtree(directory)
            removed.append(directory)
    return removed
