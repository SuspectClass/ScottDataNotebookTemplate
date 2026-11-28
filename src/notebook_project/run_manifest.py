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
import json
from pathlib import Path

MANIFEST_FILE = "manifest.json"
COMPLETE, MIXED, FAILED = "complete", "mixed", "failed"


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
