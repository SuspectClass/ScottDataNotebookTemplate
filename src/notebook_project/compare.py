"""Compare a published run's exports with a rerun's, with the snapshot tool's comparison engine.

    poe compare-exports ../pulled/synthetic-voting                       # against the report's own exports
    poe compare-exports ../pulled/synthetic-voting exports/other/synthetic-voting --review review.html

Both arguments are sealed exports folders: one a `poe publications pull` fetched, the other a run's own
(`poe execute` leaves one in `exports/<report id>/`). A snapshot compares
captures, and a sealed folder is one report's exports, so each is wrapped as a one-report capture (a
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
from civic_notebook_tools.snapshot.runner import BaselineRunner
from .config import load_report, output_directory
from civic_notebook_tools.provenance.run_manifest import MANIFEST_FILE, read_manifest
from .snapshot_adapter import SnapshotAdapter
from civic_notebook_tools.snapshot.temporary import unusable_tmpdir

NOT_COMPARED = {"publication.json"}  # what `poe publications pull` adds: it describes a publication, not the run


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


def report_exports(project_root: Path, baseline: Path) -> Path:
    """The sealed exports the report `baseline` is a run of writes by default (`<output_root>/<report id>`)."""
    manifest = sealed_manifest(baseline)
    found = output_directory(project_root, load_report(project_root, manifest["report_config"], manifest["report_id"]))
    if not (found / MANIFEST_FILE).is_file():
        raise CompareError(f"Nothing sealed to compare with: no {MANIFEST_FILE} in {found}; run `poe execute` first")
    return found


def wrap_as_capture(folder: Path, destination: Path, label: str) -> Path:
    """Copy a sealed folder into `destination` as a one-run capture, which is what the engine reads."""
    shutil.copytree(folder, destination / label / "exports",
                    ignore=shutil.ignore_patterns(*NOT_COMPARED, "failed-run"))
    (destination / MANIFEST_FILE).write_text(json.dumps({"runs": {label: {"exports_directory": "exports"}}}))
    return destination


def _differences(name: str, a: Any, b: Any) -> Provenance:
    return Provenance(name, a == b, str(a), str(b))


def _git_differences(name: str, a: Any, b: Any, length: int | None = None) -> Provenance:
    """As `_differences`, but a run made without Git records None, which is never known to be the same."""
    shown_a, shown_b = ("unknown" if value is None else str(value)[:length] for value in (a, b))
    return Provenance(name, a is not None and b is not None and shown_a == shown_b, shown_a, shown_b)


def compare_provenance(a: dict[str, Any], b: dict[str, Any]) -> list[Provenance]:
    """What the two runs were made from, one line each; inputs name what differs."""
    rows = [
        _git_differences("code commit", a["git"]["commit"], b["git"]["commit"], 8),
        _git_differences("clean tree", a["git"]["clean"], b["git"]["clean"]),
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


def compare_exports(baseline: Path, candidate: Path, *, project_root: Path, adapter: SnapshotAdapter | None = None,
                    review: Path | None = None) -> ExportComparison:
    """Compare two sealed exports folders; write an HTML review of any differences to `review`."""
    baseline, candidate = baseline.expanduser().resolve(), candidate.expanduser().resolve()
    manifest_a, manifest_b = sealed_manifest(baseline), sealed_manifest(candidate)
    adapter = adapter or SnapshotAdapter(project_root, manifest_a["report_config"], manifest_a["report_id"], read_defaults=False)
    label = f"{manifest_a['report_id']}/default"  # the snapshot code's name for a report's one run
    if manifest_b["report_id"] != manifest_a["report_id"]:
        raise CompareError(f"These are different reports: {baseline} is {manifest_a['report_id']}, "
                           f"{candidate} is {manifest_b['report_id']}")
    with tempfile.TemporaryDirectory(prefix="compare-exports-") as scratch:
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
    return f"{manifest['status']}, {settings}, commit {(manifest['git']['commit'] or 'unknown')[:8]}, {manifest['run_id']}"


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
    parser.add_argument("--project-root", type=Path, default=Path.cwd(),
                        help="Explicit project root; defaults to the invocation directory")
    parser.add_argument("baseline", type=Path, help="Sealed exports folder to compare against, e.g. a pulled run")
    parser.add_argument("candidate", type=Path, nargs="?",
                        help="Sealed exports folder to check (default: the report's exports, <output_root>/<report id>)")
    parser.add_argument("--review", type=Path, help="Write an HTML review of the differences here")
    args = parser.parse_args(argv)
    if problem := unusable_tmpdir():
        print(f"error: {problem}", file=sys.stderr)
        return 2
    try:
        root = args.project_root.resolve()
        candidate = args.candidate or report_exports(root, args.baseline.expanduser().resolve())
        comparison = compare_exports(args.baseline, candidate, project_root=root, review=args.review)
    except CompareError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(report(comparison, review=args.review))
    return 0 if comparison.identical else 1


if __name__ == "__main__":
    raise SystemExit(main())
