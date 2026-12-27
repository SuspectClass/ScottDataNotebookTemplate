"""The manifest that says how trustworthy a report output directory is.

A report's outputs live in ``<output_root>/<report id>/`` and are overwritten in place.
``manifest.json`` there describes the last full run and carries a status:

* ``complete``: the directory holds exactly the files that run produced;
* ``mixed``: it also holds files that run did not produce, or something wrote into it
  afterwards (an interactive cell, an extra file), so it is not one run's output;
* ``failed``: the last run failed; the files are from an earlier run (if any);
* ``unsealed``: a run is under way and has not been sealed yet. A notebook writes this partial
  manifest, holding only the input files it read (``input_files.InputFiles``); the runner's
  seal reads those and replaces it with the real manifest.

Imports nothing else from this package but `ignore_patterns` (which imports nothing), so any writer can mark a directory mixed.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from .ignore_patterns import matches_ignore_patterns

MANIFEST_FILE = "manifest.json"
FAILED_DIR = "failed-run"  # the executed notebook and error of the last failed run, for diagnosis
COMPLETE, MIXED, FAILED, UNSEALED = "complete", "mixed", "failed", "unsealed"
SCHEMA_VERSION = 3  # of the manifest; raise it when a field changes meaning
RUN, INTERACTIVE = "run", "interactive"  # the manifest's ``kind``: a notebook run, or an interactive export


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_manifest(directory: Path) -> dict | None:
    """The folder's manifest, or None when it has none (a folder that makes no claim).

    A manifest that exists but cannot be read is an error, not an absent one: treating it
    as absent would let a run or a writer silently ignore a damaged record.
    """
    path = directory / MANIFEST_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ValueError(f"{path} is not valid JSON ({error}); delete it or restore it") from error
    if not isinstance(value, dict):
        raise ValueError(f"{path} is not a manifest: expected a JSON object")
    return value


def write_manifest(directory: Path, manifest: dict) -> None:
    """Write the manifest through a temporary file in the same folder, so it is replaced whole or not at all."""
    # beside the manifest, not under TMPDIR: the replace must stay on one filesystem to be atomic
    handle, temporary = tempfile.mkstemp(dir=directory, prefix=".manifest-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        os.replace(temporary, directory / MANIFEST_FILE)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def mark_mixed(directory: Path, reason: str) -> None:
    """Record that something other than the last full run wrote into ``directory``.

    Does nothing when there is no manifest (the directory makes no claim) or it is
    already mixed or failed.
    """
    manifest = read_manifest(directory)
    if manifest is None or manifest.get("status") != COMPLETE:
        return
    manifest["status"] = MIXED
    manifest["mixed_reason"] = reason
    manifest["mixed_at"] = datetime.now(timezone.utc).isoformat()
    write_manifest(directory, manifest)


def publish_files(produced_dir: Path, destination: Path, previous: dict | None) -> dict[str, str]:
    """Copy the files a run produced into ``destination`` and return ``{name: sha256}``.

    Replaces this report's earlier files only: files the previous manifest lists but this
    run did not produce are deleted (stale generated files), and anything else already in
    the directory is left alone (see ``unlisted_files``). A failed run's leftovers go too.
    """
    produced = {path.relative_to(produced_dir).as_posix(): file_digest(path)
                for path in sorted(produced_dir.rglob("*")) if path.is_file() and not matches_ignore_patterns(path)}
    destination.mkdir(parents=True, exist_ok=True)
    for name in (previous or {}).get("artifacts", {}):
        if name not in produced:
            (destination / name).unlink(missing_ok=True)
    shutil.rmtree(destination / FAILED_DIR, ignore_errors=True)
    for name in produced:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(produced_dir / name, target)
    for directory in sorted((p for p in destination.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(directory.iterdir()):
            directory.rmdir()
    return produced


def unlisted_files(destination: Path, produced: dict[str, str]) -> list[str]:
    """Files in ``destination`` that the run did not produce (the manifest itself excepted)."""
    return sorted(path.relative_to(destination).as_posix() for path in destination.rglob("*")
                  if path.is_file() and not matches_ignore_patterns(path) and path.name != MANIFEST_FILE
                  and path.relative_to(destination).as_posix() not in produced)
