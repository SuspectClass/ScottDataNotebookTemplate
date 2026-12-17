"""Compare a published run's exports with a rerun's, with the snapshot tool's comparison engine.

    poe compare-exports ../pulled/novi                      # against the newest run under ../exports/novi-runs
    poe compare-exports ../pulled/novi ../exports/novi-runs/<run>/exports --review review.html

Both arguments are sealed exports folders: one a `poe publications pull` fetched, the other a run's own
(`poe execute-isolated` leaves one under `exports/` in its run folder). A snapshot compares
captures, and a sealed folder is one mode's exports, so each is wrapped as a one-mode capture (a
copy, in a temporary folder) and compared with the same engine: Word and PowerPoint packages by
content (their creation times ignored), TSV files without regard to row order, images by pixels, and
the sealed `manifest.json` by what was asked of the run.

What the two runs were made from (commit, lockfile, inputs, settings, toolchain) is reported next
to the file comparison but does not decide it: a run on other inputs or code that happens to produce
identical files is identical, and the report says what was different.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import labels
from .config import BASE_DIR, CODE_DIR
from .run_manifest import MANIFEST_FILE, read_manifest
from .runner import REPORT_ID, mode_label
from .template_snapshot.baseline_runner import BaselineRunner
from .template_snapshot.snapshot_adapter import SnapshotAdapter

NOT_COMPARED = {"publication.json"}  # what `poe publications pull` adds: it describes a publication, not the run
DEFAULT_RUNS = BASE_DIR / "exports" / "novi-runs"


class CompareError(Exception):
    """The folders cannot be compared (not sealed exports, or the engine cannot read them)."""


@dataclass(frozen=True)
class Provenance:
    name: str
    same: bool
    baseline: str
    candidate: str
    detail: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExportComparison:
    differences: list[str]  # files that differ, as "<path>: <reason>"
    compared: int  # files looked at
    equivalent: list[str]  # Office files that differ only in embedded timestamps or packaging
    provenance: list[Provenance]
    result: dict[str, Any]  # what the engine returned, for the HTML review
    baseline: Path
    candidate: Path

    @property
    def identical(self) -> bool:
        return not self.differences


def latest_run_exports(runs: Path = DEFAULT_RUNS) -> Path:
    """The sealed exports of the newest run folder under `runs`."""
    found = sorted(p.parent for p in runs.glob(f"*/exports/{MANIFEST_FILE}")) if runs.is_dir() else []
    if not found:
        raise CompareError(f"No run with a sealed exports folder under {runs}; run `poe execute-isolated` first")
    return found[-1]


def wrap_as_capture(folder: Path, destination: Path, label: str) -> Path:
    """Copy a sealed folder into `destination` as a one-mode capture, which is what the engine reads."""
    shutil.copytree(folder, destination / label / "exports",
                    ignore=shutil.ignore_patterns(*NOT_COMPARED, "failed-run"))
    (destination / MANIFEST_FILE).write_text(json.dumps({"runs": {label: {"exports_directory": "exports"}}}))
    return destination


def _differences(name: str, a: Any, b: Any) -> Provenance:
    return Provenance(name, a == b, str(a), str(b))


def compare_provenance(a: dict[str, Any], b: dict[str, Any]) -> list[Provenance]:
    """What the two runs were made from, one line each; inputs name what differs."""
    rows = [
        _differences("code commit", a["git"]["commit"][:8], b["git"]["commit"][:8]),
        _differences("clean tree", a["git"]["clean"], b["git"]["clean"]),
        _differences("lockfile", (a["lock_sha256"] or "none")[:8], (b["lock_sha256"] or "none")[:8]),
        _differences("settings", json.dumps(a["parameters"], sort_keys=True), json.dumps(b["parameters"], sort_keys=True)),
        _differences("python", a["python"].split()[0], b["python"].split()[0]),
        _differences("pandoc", a.get("pandoc"), b.get("pandoc")),
    ]
    inputs_a, inputs_b = a["inputs"], b["inputs"]
    changed = sorted(n for n in inputs_a.keys() & inputs_b.keys() if inputs_a[n] != inputs_b[n])
    only_a, only_b = sorted(inputs_a.keys() - inputs_b.keys()), sorted(inputs_b.keys() - inputs_a.keys())
    rows.append(Provenance(
        "inputs", not (changed or only_a or only_b), f"{len(inputs_a)} files", f"{len(inputs_b)} files",
        [f"changed: {n}" for n in changed] + [f"only in baseline: {n}" for n in only_a]
        + [f"only in candidate: {n}" for n in only_b]))
    return rows


def sealed_manifest(folder: Path) -> dict[str, Any]:
    manifest = read_manifest(folder) if folder.is_dir() else None
    if manifest is None:
        raise CompareError(f"Not a sealed exports folder (no {MANIFEST_FILE}): {folder}")
    return manifest


def compare_exports(baseline: Path, candidate: Path, *, adapter: SnapshotAdapter | None = None,
                    review: Path | None = None) -> ExportComparison:
    """Compare two sealed exports folders; write an HTML review of any differences to `review`."""
    baseline, candidate = baseline.expanduser().resolve(), candidate.expanduser().resolve()
    manifest_a, manifest_b = sealed_manifest(baseline), sealed_manifest(candidate)
    adapter = adapter or SnapshotAdapter(CODE_DIR, report=REPORT_ID)
    label = mode_label(adapter, bool(manifest_a["parameters"].get("INCLUDE_COMMENTARY")))
    with tempfile.TemporaryDirectory(prefix="flock-compare-") as scratch:
        wrapped_a = wrap_as_capture(baseline, Path(scratch) / "baseline", label)
        wrapped_b = wrap_as_capture(candidate, Path(scratch) / "candidate", label)
        # The engine itself: SnapshotBase.compare first verifies both sides are complete captures,
        # which a wrapped folder is not, so go to the BaselineRunner comparison it delegates to.
        result = BaselineRunner.compare(adapter, wrapped_a, wrapped_b)
        if review is not None:
            BaselineRunner.html_report(adapter, wrapped_a, wrapped_b, review, result=result)
        compared = len(adapter._review_files(wrapped_a / label) | adapter._review_files(wrapped_b / label))
    equivalent = sorted({e["path"] for e in result["ignored_package_metadata"]}
                        | {e["path"] for e in result["equivalent_packages"]})
    return ExportComparison(result["differences"], compared, equivalent, compare_provenance(manifest_a, manifest_b),
                            result, baseline, candidate)


def describe(folder: Path) -> str:
    manifest = sealed_manifest(folder)
    settings = ", ".join(f"{k}={v}" for k, v in manifest["parameters"].items())
    return f"{manifest['status']}, {settings}, commit {manifest['git']['commit'][:8]}, {manifest['run_id']}"


def report(comparison: ExportComparison, *, review: Path | None, names: tuple[str, str] = ("baseline", "candidate")) -> str:
    lines = [labels.lines((names[0].capitalize(), describe(comparison.baseline)),
                          (names[1].capitalize(), describe(comparison.candidate))), "", "What they were made from"]
    for row in comparison.provenance:
        lines.append(f"  {'same     ' if row.same else 'DIFFERENT'}  {row.name}"
                     + ("" if row.same else f": {row.baseline} vs {row.candidate}"))
        lines.extend(f"              {detail}" for detail in row.detail[:8])
        if len(row.detail) > 8:
            lines.append(f"              (+{len(row.detail) - 8} more)")
    different = len(comparison.differences)
    lines += ["", "The files",
              f"  {comparison.compared} compared: {comparison.compared - different - len(comparison.equivalent)} identical, "
              f"{len(comparison.equivalent)} equivalent (Office files differing only in embedded timestamps), "
              f"{different} different"]
    lines.extend(f"  - {difference}" for difference in comparison.differences[:20])
    if different > 20:
        lines.append(f"  (+{different - 20} more)")
    lines += ["", labels.lines((f"Exports ({names[0]})", comparison.baseline), (f"Exports ({names[1]})", comparison.candidate),
                             ("HTML review", review),
                             ("Result", "identical" if comparison.identical else f"{different} different"))]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="compare-exports", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("baseline", type=Path, help="Sealed exports folder to compare against, e.g. a pulled run")
    parser.add_argument("candidate", type=Path, nargs="?",
                        help="Sealed exports folder to check (default: the newest run under ../exports/novi-runs)")
    parser.add_argument("--review", type=Path, help="Write an HTML review of the differences here")
    args = parser.parse_args(argv)
    try:
        candidate = args.candidate or latest_run_exports()
        comparison = compare_exports(args.baseline, candidate, review=args.review)
    except CompareError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(report(comparison, review=args.review))
    return 0 if comparison.identical else 1


if __name__ == "__main__":
    raise SystemExit(main())
