"""The manifest that says how trustworthy a report output directory is.

A report's outputs live in ``<output_root>/<report id>/`` and are overwritten in place.
``manifest.json`` there describes the last full run and carries a status:

* ``complete``: the directory holds exactly the files that run produced;
* ``mixed``: it also holds files that run did not produce, or something wrote into it
  afterwards (an interactive cell, an extra file), so it is not one run's output;
* ``failed``: the last run failed; the files are from an earlier run (if any).

Imports nothing else from this package, so any writer can mark a directory mixed.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

MANIFEST_FILE = "manifest.json"
FAILED_DIR = "failed-run"  # the executed notebook and error of the last failed run, for diagnosis
COMPLETE, MIXED, FAILED = "complete", "mixed", "failed"


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_manifest(directory: Path) -> dict | None:
    path = directory / MANIFEST_FILE
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def write_manifest(directory: Path, manifest: dict) -> None:
    (directory / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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
                for path in sorted(produced_dir.rglob("*")) if path.is_file()}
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
                  if path.is_file() and path.name != MANIFEST_FILE and path.relative_to(destination).as_posix() not in produced)
