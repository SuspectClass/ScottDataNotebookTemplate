"""Remove a linked Git worktree together with the Poetry environment made for it.

Poetry keeps one virtualenv per worktree folder in its own folder outside the worktree, so a bare
`git worktree remove` leaves the environment behind. This asks Poetry to remove the environments it made for
the worktree, then asks Git to remove the worktree. Poetry follows the project folder it runs in, not the
active environment, so this is safe under `poetry run`; VIRTUAL_ENV and CONDA_PREFIX are still dropped from
its environment so nothing can redirect it. The branch is kept unless --delete-branch is given.

Poetry finds its project by walking up from the folder it runs in, and worktrees live inside the main checkout, so a
worktree without its own pyproject.toml would make `poetry env remove --all` delete the main checkout's environments.
That, a locked worktree, a worktree folder that is already gone, and a detached HEAD whose commit is on no local or remote branch
are all refused before Poetry runs.

    python -m notebook_project.worktree_remove NAME_OR_PATH [--force] [--delete-branch]
"""
import argparse
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

WORKTREES_FOLDER = Path('.claude') / 'worktrees'
ACTIVE_ENVIRONMENT_VARIABLES = ('VIRTUAL_ENV', 'CONDA_PREFIX')


class RefusedError(RuntimeError):
    """The command stopped; the message says why and what was left alone."""


@dataclass(frozen=True)
class Result:
    returncode: int
    output: str


Runner = Callable[[list[str], Path], Result]


def poetry_environment() -> dict[str, str]:
    """This process's environment without the variables that name the active environment."""
    return {k: v for k, v in os.environ.items() if k not in ACTIVE_ENVIRONMENT_VARIABLES}


def run_git(arguments: list[str], cwd: Path) -> Result:
    run = subprocess.run(['git', *arguments], cwd=cwd, capture_output=True, text=True)
    return Result(run.returncode, (run.stdout + run.stderr).strip())


def run_poetry(arguments: list[str], cwd: Path) -> Result:
    try:
        run = subprocess.run(['poetry', *arguments], cwd=cwd, env=poetry_environment(), capture_output=True, text=True)
    except FileNotFoundError:
        return Result(127, 'poetry was not found on PATH')
    return Result(run.returncode, (run.stdout + run.stderr).strip())


@dataclass(frozen=True)
class Worktree:
    path: Path
    branch: str | None
    locked: str | None = None  # None: not locked; otherwise the lock reason (possibly empty)
    detached: bool = False


def list_worktrees(git: Runner, cwd: Path) -> list[Worktree]:
    """All worktrees of the repository containing cwd; the first is the main checkout."""
    result = git(['worktree', 'list', '--porcelain'], cwd)
    if result.returncode != 0:
        raise RefusedError(f'Not inside a Git repository (run this from the main checkout): {result.output}')
    found: list[Worktree] = []
    path, branch, locked, detached = None, None, None, False
    for line in result.output.splitlines() + ['']:
        if line.startswith('worktree '):
            path, branch, locked, detached = Path(line[len('worktree '):]).resolve(), None, None, False
        elif line.startswith('branch '):
            branch = line[len('branch '):].removeprefix('refs/heads/')
        elif line == 'detached':
            detached = True
        elif line == 'locked' or line.startswith('locked '):
            locked = line[len('locked'):].strip()
        elif not line and path is not None:
            found.append(Worktree(path, branch, locked, detached))
            path = None
    return found


def find_target(name_or_path: str, worktrees: list[Worktree], cwd: Path) -> Worktree:
    main = worktrees[0]
    name_or_path = name_or_path.rstrip('/') or name_or_path
    named = (main.path / WORKTREES_FOLDER / name_or_path)
    listed = {worktree.path for worktree in worktrees}
    candidate = named if '/' not in name_or_path and (named.exists() or named.resolve() in listed) else Path(name_or_path)
    path = candidate.resolve() if candidate.is_absolute() else (cwd / candidate).resolve()
    if path == main.path:
        raise RefusedError(f'{path} is the main checkout; only linked worktrees can be removed.')
    for worktree in worktrees[1:]:
        if worktree.path == path:
            return worktree
    raise RefusedError(f'{path} is not a linked worktree of this repository (see `git worktree list`).')


def remove(name_or_path: str, cwd: Path, *, force: bool = False, delete_branch: bool = False,
           git: Runner = run_git, poetry: Runner = run_poetry) -> None:
    cwd = cwd.resolve()
    target = find_target(name_or_path, list_worktrees(git, cwd), cwd)
    if cwd == target.path or target.path in cwd.parents:
        raise RefusedError(f'The current directory is inside {target.path}; run this from the main checkout.')
    # Checked first: `git worktree prune` skips locked entries, so a locked stale one must be unlocked first.
    if target.locked is not None:
        reason = f' (reason: {target.locked})' if target.locked else ''
        raise RefusedError(f'{target.path} is locked{reason}. Nothing was removed; if it is safe to proceed, run '
                           f'`git worktree unlock {target.path}` and then this command again.')
    if not target.path.is_dir():
        raise RefusedError(f'The folder {target.path} no longer exists, but Git still lists it as a worktree. Run '
                           f'`git worktree prune` to drop the stale entry, then delete any orphan Poetry environment '
                           f'(<project>-<hash>-py<version> in the folder `poetry config virtualenvs.path` prints) by hand '
                           f'when no checkout uses it. Nothing was removed.')
    if not (target.path / 'pyproject.toml').is_file():
        raise RefusedError(f'{target.path} has no pyproject.toml of its own, so Poetry would use the project it sits '
                           f'inside, and its environment cannot be told apart from the main checkout\'s. Nothing was '
                           f'removed. Remove the worktree by hand: `git worktree remove {target.path}`, then delete '
                           f'its environment (<project>-<hash>-py<version> in the folder `poetry config virtualenvs.path` '
                           f'prints) if there is one.')
    if target.detached and not force:
        contained = git(['for-each-ref', '--contains', 'HEAD', '--format=%(refname)', 'refs/heads', 'refs/remotes'],
                        target.path)
        if contained.returncode != 0:
            raise RefusedError(f'Could not check the detached HEAD of {target.path}: {contained.output}')
        # run_git merges stderr into the output, so count only ref lines, not warnings.
        if not any(line.startswith('refs/') for line in contained.output.splitlines()):
            raise RefusedError(f'{target.path} is on a detached HEAD whose commit is on no branch or remote branch, '
                               f'so removing it would lose that commit (nothing was removed). Create a branch for it '
                               f'or pass --force.')
    if not force:
        status = git(['-C', str(target.path), 'status', '--porcelain'], cwd)
        if status.returncode != 0:
            raise RefusedError(f'Could not check {target.path}: {status.output}')
        if status.output:
            raise RefusedError(f'{target.path} has uncommitted changes (nothing was removed); '
                               f'commit or discard them, or pass --force.\n{status.output}')

    env = poetry(['env', 'remove', '--all'], target.path)
    if env.returncode != 0:
        raise RefusedError(f'poetry env remove failed (nothing else was removed): {env.output}')
    print(env.output or f'No Poetry environment found for {target.path}.')

    removed = git(['worktree', 'remove', *(['--force'] if force else []), str(target.path)], cwd)
    if removed.returncode != 0:
        raise RefusedError(f'git worktree remove failed: {removed.output}\n'
                           f'The Poetry environment was already removed; `poetry install` rebuilds it if you continue.')
    print(f'Removed worktree {target.path}')

    if target.branch is None:
        if delete_branch:
            print('The worktree was on a detached HEAD, so there is no branch to delete.')
        return
    if not delete_branch:
        print(f'Kept branch {target.branch} (use --delete-branch to delete it once merged).')
        return
    deleted = git(['branch', '-d', target.branch], cwd)
    print(deleted.output if deleted.returncode == 0 else f'Kept branch {target.branch}: {deleted.output}')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Remove a linked Git worktree and its Poetry environment.')
    parser.add_argument('target', metavar='NAME_OR_PATH', help='a folder under .claude/worktrees, or a path')
    parser.add_argument('--force', action='store_true', help='remove even with uncommitted changes')
    parser.add_argument('--delete-branch', action='store_true', help='also run git branch -d on its branch')
    args = parser.parse_args(argv)
    try:
        remove(args.target, Path.cwd(), force=args.force, delete_branch=args.delete_branch)
    except RefusedError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
