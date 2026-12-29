import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from notebook_project import worktree_remove as wr


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True, check=True).stdout


PYPROJECT = """[project]
name = "fakeproject"
version = "0.0.1"
requires-python = ">=3.10"

[tool.poetry]
package-mode = false

[build-system]
requires = ["poetry-core"]
build-backend = "poetry.core.masonry.api"
"""


@pytest.fixture
def repo(tmp_path):
    main = tmp_path / 'main'
    main.mkdir()
    git(main, 'init', '-q', '-b', 'main')
    (main / 'pyproject.toml').write_text(PYPROJECT)
    git(main, 'add', 'pyproject.toml')
    git(main, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'init')
    work = main / '.claude' / 'worktrees' / 'work'
    git(main, 'worktree', 'add', '-q', str(work), '-b', 'work')
    return main.resolve(), work.resolve()


class FakePoetry:
    def __init__(self, result=wr.Result(0, 'Deleted virtualenv: /venvs/work-env')):
        self.result, self.calls, self.log = result, [], None

    def __call__(self, arguments, cwd):
        self.calls.append((arguments, cwd))
        if self.log is not None:
            self.log.append('poetry')
        return self.result


def logging_git(log):
    def run(arguments, cwd):
        if arguments[:2] == ['worktree', 'remove']:
            log.append('git-worktree-remove')
        return wr.run_git(arguments, cwd)
    return run


def test_refuses_the_main_checkout(repo):
    main, _ = repo
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='main checkout'):
        wr.remove(str(main), main, poetry=poetry)
    assert poetry.calls == []


def test_refuses_a_folder_that_is_not_a_worktree(repo, tmp_path):
    main, _ = repo
    (tmp_path / 'other').mkdir()
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='not a linked worktree'):
        wr.remove(str(tmp_path / 'other'), main, poetry=poetry)
    assert poetry.calls == [] and (tmp_path / 'other').is_dir()


def test_refuses_outside_a_git_repository(tmp_path):
    with pytest.raises(wr.RefusedError, match='Not inside a Git repository'):
        wr.remove('work', tmp_path, poetry=FakePoetry())


def test_refuses_from_inside_the_target(repo):
    main, work = repo
    (work / 'sub').mkdir()
    poetry = FakePoetry()
    for cwd in (work, work / 'sub'):
        with pytest.raises(wr.RefusedError, match='inside'):
            wr.remove(str(work), cwd, poetry=poetry)
    assert poetry.calls == [] and work.is_dir()


def test_dirty_worktree_is_refused_before_the_environment_is_touched(repo):
    main, work = repo
    (work / 'new.txt').write_text('untracked')
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='uncommitted'):
        wr.remove('work', main, poetry=poetry)
    assert poetry.calls == [] and work.is_dir()


def test_force_removes_a_dirty_worktree(repo):
    main, work = repo
    (work / 'new.txt').write_text('untracked')
    wr.remove('work', main, force=True, poetry=FakePoetry())
    assert not work.exists()


def test_environment_is_removed_before_the_worktree(repo):
    main, work = repo
    log: list[str] = []
    poetry = FakePoetry()
    poetry.log = log
    wr.remove('work', main, git=logging_git(log), poetry=poetry)
    assert log == ['poetry', 'git-worktree-remove']
    assert poetry.calls == [(['env', 'remove', '--all'], work)]
    assert not work.exists()


def test_an_absolute_path_works_from_any_directory_in_the_repository(repo):
    main, work = repo
    wr.remove(str(work), main, poetry=FakePoetry())
    assert not work.exists()


def test_no_environment_is_fine(repo, capsys):
    main, work = repo
    wr.remove('work', main, poetry=FakePoetry(wr.Result(0, '')))
    assert not work.exists()
    assert 'No Poetry environment' in capsys.readouterr().out


def test_poetry_failure_stops_before_the_worktree_is_removed(repo):
    main, work = repo
    with pytest.raises(wr.RefusedError, match='poetry env remove failed'):
        wr.remove('work', main, poetry=FakePoetry(wr.Result(127, 'poetry was not found on PATH')))
    assert work.is_dir()


def test_branch_is_kept_by_default(repo, capsys):
    main, _ = repo
    wr.remove('work', main, poetry=FakePoetry())
    assert 'work' in git(main, 'branch')
    assert 'Kept branch work' in capsys.readouterr().out


def test_delete_branch_deletes_a_merged_branch(repo):
    main, _ = repo
    wr.remove('work', main, delete_branch=True, poetry=FakePoetry())
    assert 'work' not in git(main, 'branch')


def test_delete_branch_keeps_an_unmerged_branch(repo, capsys):
    main, work = repo
    git(work, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'unmerged')
    wr.remove('work', main, delete_branch=True, poetry=FakePoetry())
    assert not work.exists() and 'work' in git(main, 'branch')
    assert 'Kept branch work' in capsys.readouterr().out


def test_poetry_subprocess_does_not_see_the_active_environment(repo, tmp_path, monkeypatch):
    main, work = repo
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    seen = tmp_path / 'seen.txt'
    script = bin_dir / 'poetry'
    script.write_text(f'#!/bin/sh\necho "VIRTUAL_ENV=${{VIRTUAL_ENV-unset}} CONDA_PREFIX=${{CONDA_PREFIX-unset}}" > {seen}\n'
                      'echo Deleted virtualenv: fake\n')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv('PATH', f'{bin_dir}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('VIRTUAL_ENV', '/some/active/env')
    monkeypatch.setenv('CONDA_PREFIX', '/some/conda')
    wr.remove('work', main)
    assert seen.read_text().strip() == 'VIRTUAL_ENV=unset CONDA_PREFIX=unset'
    assert not work.exists()


def commit(cwd, message='more'):
    git(cwd, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', message)


def test_worktree_without_its_own_pyproject_is_refused(repo):
    main, work = repo
    git(work, 'rm', '-q', 'pyproject.toml')
    commit(work)
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='no pyproject.toml of its own') as refused:
        wr.remove('work', main, force=True, poetry=poetry)
    assert 'git worktree remove' in str(refused.value)
    assert poetry.calls == [] and work.is_dir()


@pytest.fixture
def real_poetry(tmp_path, monkeypatch):
    """Real Poetry with a throwaway cache, ignoring any user-level or POETRY_* settings; returns the environments folder."""
    if shutil.which('poetry') is None:
        pytest.skip('needs Poetry')
    for name in [name for name in os.environ if name.startswith('POETRY_')]:
        monkeypatch.delenv(name)
    cache = tmp_path / 'poetry-cache'
    monkeypatch.setenv('POETRY_CACHE_DIR', str(cache))
    monkeypatch.setenv('POETRY_VIRTUALENVS_PATH', str(cache / 'virtualenvs'))
    monkeypatch.setenv('POETRY_VIRTUALENVS_IN_PROJECT', 'false')
    monkeypatch.delenv('VIRTUAL_ENV', raising=False)
    return cache / 'virtualenvs'


def make_environment(folder):
    made = wr.run_poetry(['env', 'use', sys.executable], folder)
    assert made.returncode == 0, made.output


def test_refusal_keeps_the_parent_projects_real_poetry_environment(repo, real_poetry):
    """Real Poetry: from a folder with no pyproject.toml it would remove the parent's environment."""
    main, work = repo
    make_environment(main)
    before = sorted(p.name for p in real_poetry.glob('fakeproject-*'))
    assert before
    git(work, 'rm', '-q', 'pyproject.toml')
    commit(work)
    with pytest.raises(wr.RefusedError, match='no pyproject.toml'):
        wr.remove('work', main)
    assert sorted(p.name for p in real_poetry.glob('fakeproject-*')) == before


def test_pyproject_symlinked_into_the_main_checkout_removes_only_the_targets_own_environment(repo, real_poetry):
    main, work = repo
    git(work, 'rm', '-q', 'pyproject.toml')
    (work / 'pyproject.toml').symlink_to(main / 'pyproject.toml')
    git(work, 'add', 'pyproject.toml')
    commit(work)
    make_environment(main)
    mains = sorted(p.name for p in real_poetry.glob('fakeproject-*'))
    make_environment(work)
    assert len(list(real_poetry.glob('fakeproject-*'))) == 2
    wr.remove('work', main)
    assert not work.exists()
    assert sorted(p.name for p in real_poetry.glob('fakeproject-*')) == mains


def test_locked_worktree_is_refused_before_the_environment_is_touched(repo):
    main, work = repo
    git(main, 'worktree', 'lock', '--reason', 'claude session 42', str(work))
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='locked') as refused:
        wr.remove('work', main, force=True, poetry=poetry)
    assert 'claude session 42' in str(refused.value) and 'git worktree unlock' in str(refused.value)
    assert poetry.calls == [] and work.is_dir()


def test_locked_worktree_without_a_reason_is_refused(repo):
    main, work = repo
    git(main, 'worktree', 'lock', str(work))
    with pytest.raises(wr.RefusedError, match='is locked'):
        wr.remove('work', main, poetry=FakePoetry())
    assert work.is_dir()


def detach(work):
    git(work, 'checkout', '-q', '--detach')


def test_detached_head_on_a_branch_is_allowed(repo):
    main, work = repo
    detach(work)
    wr.remove('work', main, poetry=FakePoetry())
    assert not work.exists()


def test_detached_head_with_an_unreferenced_commit_is_refused_without_force(repo):
    main, work = repo
    detach(work)
    commit(work, 'only here')
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='detached HEAD') as refused:
        wr.remove('work', main, poetry=poetry)
    assert '--force' in str(refused.value)
    assert poetry.calls == [] and work.is_dir()


def test_detached_head_whose_commit_is_only_tagged_is_refused(repo):
    main, work = repo
    detach(work)
    commit(work, 'only tagged')
    git(work, 'tag', 'keepsake')
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='detached HEAD'):
        wr.remove('work', main, poetry=poetry)
    assert poetry.calls == [] and work.is_dir()


def test_a_warning_in_the_containment_output_does_not_count_as_a_branch(repo):
    main, work = repo
    detach(work)

    def noisy_git(arguments, cwd):
        if arguments[:1] == ['for-each-ref']:
            return wr.Result(0, 'warning: refname is ambiguous (see refs/heads/x)')
        return wr.run_git(arguments, cwd)
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='detached HEAD'):
        wr.remove('work', main, git=noisy_git, poetry=poetry)
    assert poetry.calls == [] and work.is_dir()


def test_a_failed_containment_check_is_an_error(repo):
    main, work = repo
    detach(work)

    def failing_git(arguments, cwd):
        if arguments[:1] == ['for-each-ref']:
            return wr.Result(128, 'fatal: boom')
        return wr.run_git(arguments, cwd)
    with pytest.raises(wr.RefusedError, match='Could not check the detached HEAD'):
        wr.remove('work', main, git=failing_git, poetry=FakePoetry())
    assert work.is_dir()


def test_detached_head_with_an_unreferenced_commit_is_removed_with_force(repo, capsys):
    main, work = repo
    detach(work)
    commit(work, 'only here')
    wr.remove('work', main, force=True, delete_branch=True, poetry=FakePoetry())
    assert not work.exists()
    assert 'no branch to delete' in capsys.readouterr().out


def test_delete_branch_on_a_detached_head_says_there_is_no_branch(repo, capsys):
    main, work = repo
    detach(work)
    wr.remove('work', main, delete_branch=True, poetry=FakePoetry())
    assert 'no branch to delete' in capsys.readouterr().out
    assert 'work' in git(main, 'branch')


def test_locked_and_stale_worktree_is_told_to_unlock_not_to_prune(repo):
    main, work = repo
    git(main, 'worktree', 'lock', '--reason', 'session', str(work))
    shutil.rmtree(work)
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='is locked') as refused:
        wr.remove('work', main, force=True, poetry=poetry)
    assert 'git worktree unlock' in str(refused.value) and 'prune' not in str(refused.value)
    assert poetry.calls == []


@pytest.mark.parametrize('force', [False, True])
def test_stale_worktree_is_refused_without_running_poetry(repo, force):
    main, work = repo
    shutil.rmtree(work)
    poetry = FakePoetry()
    with pytest.raises(wr.RefusedError, match='no longer exists') as refused:
        wr.remove('work', main, force=force, poetry=poetry)
    assert 'git worktree prune' in str(refused.value) and 'by hand' in str(refused.value)
    assert poetry.calls == []


def test_a_trailing_slash_on_the_name_is_ignored(repo):
    main, work = repo
    wr.remove('work/', main, poetry=FakePoetry())
    assert not work.exists()


def test_a_relative_path_is_resolved_from_the_current_directory(repo):
    main, work = repo
    wr.remove('.claude/worktrees/work/', main, poetry=FakePoetry())
    assert not work.exists()
