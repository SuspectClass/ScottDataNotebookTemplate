"""Seal a mode's exports: write the manifest that says what is in them and what made them.

`run_mode` calls `seal_exports` through the adapter's `finalize_exports` hook, so every run of
a mode (`poe execute` and each mode of a snapshot capture) produces a sealed folder. The manifest
is written last, over what the run left in the exports, and lists every file with its hash. It
holds no absolute paths, so it describes the run, not the machine: with the commit, lockfile,
interpreter, Pandoc, parameters and input hashes another person can rerun it.

A run that fails keeps the earlier manifest and marks it failed (`runner.execute`); anything
that writes into a sealed folder afterwards should call `run_manifest.mark_mixed`.
"""

from __future__ import annotations

import platform
import sys
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from .config import expand_inputs
from .lockcheck import require_locked_environment
from .run_manifest import COMPLETE, FAILED_DIR, MANIFEST_FILE, file_digest, write_manifest
from .unredacted import unredacted_inputs

if TYPE_CHECKING:  # the adapter imports this module to seal from its finalize_exports hook
    from .snapshot_adapter import SnapshotAdapter

IGNORED = {".DS_Store"}


def produced_files(directory: Path) -> dict[str, str]:
    """Every file in the folder except the manifest itself, as ``{relative name: sha256}``."""
    return {path.relative_to(directory).as_posix(): file_digest(path)
            for path in sorted(directory.rglob("*"))
            if path.is_file() and path.name not in IGNORED and path.name != MANIFEST_FILE
            and FAILED_DIR not in path.relative_to(directory).parts}


@dataclass(frozen=True)
class FolderDifferences:
    """How a folder, read now, differs from the files its manifest lists."""

    missing: list[str]  # listed, but not in the folder
    unlisted: list[str]  # in the folder, but not listed
    changed: list[str]  # listed and present, but with different content

    def problems(self) -> list[str]:
        return ([f"missing: {name}" for name in self.missing]
                + [f"not listed in the manifest: {name}" for name in self.unlisted]
                + [f"changed since it was hashed: {name}" for name in self.changed])


def compare_folder(folder: Path, manifest: dict) -> FolderDifferences:
    """Read the folder now and compare it with the `artifacts` of `manifest`.

    A manifest's status cannot be kept true after it is written: something that writes into
    the exports directly (a notebook cell run in JupyterLab) cannot call `mark_mixed`. So it is
    checked when it is relied on, here after a run has copied its files into the exports. The
    answer is true at the moment it is given; a folder can change afterwards.
    """
    listed = manifest.get("artifacts") or {}
    present = produced_files(folder)
    return FolderDifferences(
        missing=sorted(set(listed) - set(present)),
        unlisted=sorted(set(present) - set(listed)),
        changed=sorted(name for name in set(listed) & set(present) if listed[name] != present[name]))


def absolute_paths(value: object, path: str = "") -> list[str]:
    """Where in a manifest a value looks like an absolute path (it would describe one machine)."""
    if isinstance(value, dict):  # file names are keys, so they are checked as well as values
        return [found for key, item in value.items()
                for found in [*absolute_paths(key, f"{path}/{key}"), *absolute_paths(item, f"{path}/{key}")]]
    if isinstance(value, list):
        return [found for index, item in enumerate(value) for found in absolute_paths(item, f"{path}/{index}")]
    return [path] if isinstance(value, str) and (value.startswith("/") or value[1:3] == ":\\") else []


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:10]


class PublishNotFinished(RuntimeError):
    """A run was replacing the folder's files and did not finish: they may be part old, part new."""


def seal_exports(adapter: SnapshotAdapter, label: str, exports: Path) -> None:
    """Write ``manifest.json`` into `exports`, the exports of the mode `label` that just ran.

    Call this only from `run_mode` (through the adapter's `finalize_exports`). The settings are
    the mode's own: what `run_mode` injected into the notebook. The inputs are hashed from the
    directory the run read.

    The status is `complete` because `run_mode` refuses to start unless the exports are empty, so
    the folder holds exactly this run's files. It does not stay `complete` for the folder's life:
    `execute` writes `mixed` when it publishes into a folder that holds other files, a later
    writer calls `mark_mixed`, and a failed or interrupted run marks the manifest failed.
    """
    report, parameters = adapter.members[label]
    inputs = adapter.input_directory(report).resolve()
    input_files = expand_inputs(inputs, report.inputs)
    lock = adapter.root / "poetry.lock"
    manifest = {
        "schema_version": 3, "kind": "run",
        "run_id": new_run_id(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": COMPLETE,
        "report_id": report.id, "report_config": adapter.config, "report_contract": asdict(report),
        "parameters": parameters,
        "inputs": {path.relative_to(inputs).as_posix(): file_digest(path) for path in input_files},
        # Inputs under a directory marked .unredacted, so a step that publishes can refuse a run that has any.
        "unredacted_inputs": unredacted_inputs(input_files, relative_to=inputs),
        "git": adapter.git_at_start(),  # the state the run started from, not what it is when it ends
        "lock_sha256": file_digest(lock) if lock.is_file() else None,
        "environment_matches_lock": require_locked_environment(adapter.root) if adapter.check_lock else None,
        "python": sys.version, "platform": platform.platform(),
        "pandoc": adapter.external_version("pandoc", "--version"),
        "artifacts": produced_files(exports),
    }
    if found := absolute_paths(manifest):
        raise ValueError("The manifest would record absolute paths: " + ", ".join(found))
    write_manifest(exports, manifest)
