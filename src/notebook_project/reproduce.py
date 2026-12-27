"""Check that a published run can be reproduced: rerun it from the code and lockfile it names and compare.

    poe publications pull --from official --to ../pulled/synthetic-voting   # the published run
    poe checkout-run ../pulled/synthetic-voting                             # the commit and lockfile its manifest names
    poe reproduce ../pulled/synthetic-voting                                # rerun with its settings, then compare

`reproduce` first checks that this checkout is what the manifest says made the run (commit, clean
tree, lockfile, environment built from it, inputs), because a rerun from anything else proves
nothing; with `--force` it runs anyway and the comparison reports what differed. It then reruns the
report with the manifest's own settings (`poe execute`, into `exports/reproduced/`) and compares the rerun's sealed
exports with the pulled ones (`poe compare-exports`). `checkout-run` moves to the commit the
manifest names, if the working tree is clean, and brings the environment in line with its lockfile. `poetry
install` adds what is missing and fixes versions without removing optional groups. Only if installed packages
still disagree with the lockfile does it say so and run `poetry sync`, which also removes those groups.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .compare import CompareError, compare_exports, report, sealed_manifest
from .git_provenance import git_state
from .lockcheck import require_locked_environment
from .run_manifest import file_digest
from .runner import execute
from .snapshot_adapter import SnapshotAdapter


@dataclass(frozen=True)
class Facts:
    """What this checkout is, to set against what a manifest says made the run."""

    commit: str | None
    clean: bool | None
    changed: list[str] = field(default_factory=list)
    lock_sha256: str | None = None
    inputs: dict[str, str] = field(default_factory=dict)
    missing_inputs: str | None = None
    environment_problem: str | None = None


def gather_facts(adapter: SnapshotAdapter, manifest: dict[str, Any]) -> Facts:
    """What this checkout is. Only the inputs the manifest names are read: which files a notebook reads is known
    only from a run, so a file here that the run did not read cannot be found out."""
    git = git_state(adapter.root)
    lock = adapter.root / "poetry.lock"
    data_dir = adapter.input_directory(adapter.reports[0])
    present = {name: data_dir / name for name in manifest["inputs"] if (data_dir / name).is_file()}
    inputs = {name: file_digest(path) for name, path in present.items()}
    absent = sorted(manifest["inputs"].keys() - present.keys())
    missing = (f"{', '.join(absent[:6])}" + (f" (+{len(absent) - 6} more)" if len(absent) > 6 else "")
               + f" under {data_dir}") if absent else None
    problem = None
    try:
        require_locked_environment(adapter.root)
    except RuntimeError as error:
        problem = str(error)
    return Facts(git["commit"], git["clean"], git["changed_files"], file_digest(lock) if lock.is_file() else None,
                 inputs, missing, problem)


def check_checkout(manifest: dict[str, Any], facts: Facts, baseline: Path) -> list[str]:
    """What is wrong with this checkout as a place to reproduce the run from (none: it is the right one)."""
    problems = []
    wanted = manifest["git"]["commit"]
    if wanted is None:
        problems.append("The run records no Git commit, so there is no way to tell which code made it.")
    elif facts.commit != wanted:
        here = facts.commit[:8] if facts.commit else "not a Git repository"
        problems.append(f"This checkout is at {here}, but the run was made at {wanted[:8]}. "
                        f"Run `poetry run poe checkout-run {baseline}` (or `git checkout {wanted}`).")
    if facts.clean is not True:
        listed = ", ".join(facts.changed[:5]) + (" ..." if len(facts.changed) > 5 else "")
        problems.append(f"The working tree has uncommitted changes ({listed}); the run was made from a clean tree. "
                        "Commit or stash them.")
    if manifest.get("lock_sha256") and facts.lock_sha256 != manifest["lock_sha256"]:
        problems.append("poetry.lock is not the run's lockfile "
                        f"({(facts.lock_sha256 or 'none')[:8]} here, {manifest['lock_sha256'][:8]} in the run).")
    if facts.environment_problem:
        problems.append(facts.environment_problem)
    if facts.missing_inputs:
        problems.append(f"Inputs are missing here: {facts.missing_inputs}")
    else:
        wanted_inputs = manifest["inputs"]
        changed = sorted(n for n in facts.inputs.keys() & wanted_inputs.keys() if facts.inputs[n] != wanted_inputs[n])
        if changed:
            problems.append("The inputs here are not the run's inputs (changed: " + "; ".join(changed[:6]) + ").")
    return problems


def reproduce(baseline: Path, *, project_root: Path, review: Path | None = None, force: bool = False,
              adapter: SnapshotAdapter | None = None, run: Callable[..., Path] = execute) -> int:
    """Rerun the published run `baseline` and compare; 0 identical, 1 differs, 2 could not be tried."""
    manifest = sealed_manifest(baseline.expanduser().resolve())
    adapter = adapter or SnapshotAdapter(project_root, manifest["report_config"], manifest["report_id"], read_defaults=False)
    problems = check_checkout(manifest, gather_facts(adapter, manifest), baseline)
    if problems and not force:
        print("This checkout is not what the run was made from, so a rerun would prove nothing:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("(--force reruns anyway; the comparison then shows what differed.)", file=sys.stderr)
        return 2
    if problems:
        print("Rerunning anyway (--force); this checkout differs from the run:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
    print(f"Rerunning with the run's settings: {manifest['parameters']}", flush=True)
    reruns = adapter.root / "exports" / "reproduced"  # beside the report's own exports, which a rerun must not replace
    reruns.mkdir(parents=True, exist_ok=True)
    rerun = run(adapter.root, config=manifest["report_config"], report_id=manifest["report_id"],
                output_root=Path(tempfile.mkdtemp(prefix=f"{manifest['run_id']}-", dir=reruns)),
                parameters=manifest["parameters"])
    print()
    comparison = compare_exports(baseline, rerun, project_root=adapter.root, adapter=adapter, review=review)
    print(report(comparison, review=review, names=("published", "rerun")))
    return 0 if comparison.identical else 1


def run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def poetry_sync(root: Path) -> None:
    subprocess.run(["poetry", "sync"], cwd=root, check=True)


def poetry_install(root: Path) -> None:
    subprocess.run(["poetry", "install"], cwd=root, check=True)


def checkout_run(baseline: Path, *, root: Path, sync: Callable[[Path], None] = poetry_sync,
                 install: Callable[[Path], None] = poetry_install) -> int:
    """Move this checkout to the commit the run's manifest names, and its environment to the lockfile."""
    manifest = sealed_manifest(baseline.expanduser().resolve())
    wanted = manifest["git"]["commit"]
    if wanted is None:
        print("The run records no Git commit, so there is nothing to check out.", file=sys.stderr)
        return 2
    state = git_state(root)
    if state["commit"] == wanted:
        print(f"Already at {wanted[:8]}.")
    else:
        if state["clean"] is not True:
            print("The working tree has uncommitted changes; commit or stash them first.", file=sys.stderr)
            return 2
        if run_git(root, "cat-file", "-e", f"{wanted}^{{commit}}").returncode:
            print(f"{wanted[:8]} is not here; fetching.", flush=True)
            run_git(root, "fetch", "origin")
            if run_git(root, "cat-file", "-e", f"{wanted}^{{commit}}").returncode:
                print(f"Commit {wanted} is not in this repository or its origin.", file=sys.stderr)
                return 2
        checkout = run_git(root, "checkout", "--detach", wanted)
        if checkout.returncode:
            print(checkout.stderr.strip(), file=sys.stderr)
            return 2
        print(f"Checked out {wanted[:8]} (detached). To come back: `git switch -`.")
    install(root)  # adds what is missing and fixes versions; leaves optional groups in place
    try:
        require_locked_environment(root)  # what is left: packages the lock does not list, which only a sync removes
    except RuntimeError as error:
        print(f"{error}\nSyncing. This also removes optional groups such as storage "
              "(`poetry install --with storage` brings that one back).", flush=True)
        sync(root)
    print(f"Now: poetry run poe reproduce {baseline}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reproduce", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project-root", type=Path, default=Path.cwd(),
                        help="Explicit project root; defaults to the invocation directory")
    commands = parser.add_subparsers(dest="command", required=True)
    rerun = commands.add_parser("run", help="Rerun a pulled run and compare")
    rerun.add_argument("baseline", type=Path, help="The pulled run (a sealed exports folder)")
    rerun.add_argument("--review", type=Path, help="Write an HTML review of any differences here")
    rerun.add_argument("--force", action="store_true", help="Rerun even if this checkout is not what made the run")
    checkout = commands.add_parser("checkout", help="Move to the commit and lockfile a pulled run names")
    checkout.add_argument("baseline", type=Path, help="The pulled run (a sealed exports folder)")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    try:
        if args.command == "checkout":
            return checkout_run(args.baseline, root=root)
        return reproduce(args.baseline, project_root=root, review=args.review, force=args.force)
    except CompareError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
