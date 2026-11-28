"""Git provenance for a run: the commit it starts from, whether the tree is clean, what differs.

Shared by ``poe execute`` and the snapshot tool; imports nothing else from this package.
"""
from pathlib import Path
import subprocess
import sys


def git_state(root: Path, *, skip: bool = False) -> dict:
    """The Git revision a run starts from, whether the tree is clean, and what differs.

    "Clean" means nothing differs from HEAD: no modified, staged or untracked
    (non-ignored) files. Only names are recorded, never file contents or hashes.

    Git being unavailable is a state we can describe, so it is recorded with a reason
    and the run continues: ``skip``, git not installed, no repository, or a repository
    with no commits yet. A repository whose Git commands fail is a broken environment,
    and raises with Git's own message (``--no-git`` skips Git provenance).
    """
    def unavailable(reason: str) -> dict:
        return {"commit": None, "clean": None, "changed_files": [], "note": reason}

    def git(*args: str, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
        if result.returncode not in ok:
            raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()} "
                               "(use --no-git to skip Git provenance)")
        return result

    if skip:
        return unavailable("skipped (--no-git)")
    if not any((directory / ".git").exists() for directory in (root, *root.parents)):
        return unavailable("not a Git repository")
    try:
        head = git("rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1))  # 1: no such commit
    except FileNotFoundError:
        return unavailable("git is not installed")
    if head.returncode:
        return unavailable("the repository has no commits yet")
    # -z: NUL-separated names, safe for spaces and newlines in file names.
    modified = git("diff", "--name-only", "--no-renames", "-z", "HEAD").stdout  # staged or not
    untracked = git("ls-files", "--others", "--exclude-standard", "-z").stdout  # not ignored
    changed = sorted({name for name in (modified + untracked).split("\0") if name})
    return {"commit": head.stdout.strip(), "clean": not changed, "changed_files": changed}


def warn_if_unclean(git: dict, what: str) -> None:
    """Print a warning to stderr when ``what`` (a "run" or "capture") cannot be tied to a clean revision."""
    if git["clean"] is None:
        print(f"WARNING: no Git revision recorded ({git['note']}); this {what} cannot be tied to a revision.",
              file=sys.stderr)
    elif not git["clean"]:
        listed = ", ".join(git["changed_files"][:10]) + (" ..." if len(git["changed_files"]) > 10 else "")
        print(f"WARNING: {what} starts from an unclean working tree ({len(git['changed_files'])} changed "
              f"file(s): {listed}). Results may not be reproducible from commit {git['commit'][:12]} alone.",
              file=sys.stderr)
