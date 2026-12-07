"""A Git worktree shares files kept outside Git with its main checkout and keeps tracked ones."""

import subprocess

import pytest

from notebook_project.config import load_reports, location_base, output_directory, shared_root
from notebook_project.snapshot_adapter import SnapshotAdapter

CONFIG = '''[[reports]]
id = "example"
source = "notebooks/example.py"
slug = "example"
title = "Example"
input_root = "../data"
inputs = ["data.csv"]
required_templates = []
required_tables = []
required_artifacts = ["example.md", "example.docx"]
'''


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture(autouse=True)
def no_override(monkeypatch):
    monkeypatch.delenv("NOTEBOOK_PROJECT_ROOT", raising=False)


@pytest.fixture
def workspace(tmp_path):
    """workspace/code is the main checkout; workspace/data is shared; the worktree is elsewhere."""
    main = tmp_path / "workspace" / "code"
    (main / "config").mkdir(parents=True)
    (main / "config" / "reports.toml").write_text(CONFIG)
    (main / "notebooks").mkdir()
    (main / "notebooks" / "example.py").write_text('# %% tags=["parameters"]\nVALUE = 1\n')
    (tmp_path / "workspace" / "data").mkdir()
    (tmp_path / "workspace" / "data" / "data.csv").write_text("id\n001\n")
    git(main, "init", "-q")
    git(main, "add", ".")
    git(main, "commit", "-q", "-m", "x")
    worktree = tmp_path / "elsewhere" / "feature"
    git(main, "worktree", "add", "-q", str(worktree))
    return main.resolve(), worktree.resolve(), (tmp_path / "workspace").resolve()


def test_a_main_checkout_is_its_own_shared_root(workspace):
    main, _, _ = workspace
    assert shared_root(main) == main


def test_a_worktree_finds_its_main_checkout_through_git(workspace):
    main, worktree, _ = workspace
    assert shared_root(worktree) == main


def test_locations_that_leave_the_project_are_shared_and_the_rest_stay(workspace):
    main, worktree, _ = workspace
    assert location_base(worktree, "../data") == main
    assert location_base(worktree, "../../x/../y") == main
    assert location_base(worktree, "../..") == main
    assert location_base(worktree, "exports/../../x") == main
    assert location_base(worktree, "exports/../logs") == worktree  # normalizes to a location inside
    assert location_base(worktree, "exports") == worktree
    assert location_base(worktree, ".snapshots") == worktree
    assert location_base(main, "../data") == main


def test_the_environment_variable_names_the_shared_root_explicitly(workspace, monkeypatch, tmp_path):
    _, worktree, _ = workspace
    monkeypatch.setenv("NOTEBOOK_PROJECT_ROOT", str(tmp_path / "other"))
    assert shared_root(worktree) == (tmp_path / "other").resolve()


def test_a_main_checkout_marked_bare_is_still_its_own_shared_root(workspace):
    main, _, _ = workspace
    git(main, "config", "core.bare", "true")  # some setups leave this on beside a working tree
    assert shared_root(main) == main


def test_a_folder_that_is_not_a_repository_is_its_own_shared_root(tmp_path):
    assert shared_root(tmp_path) == tmp_path.resolve()


def test_git_not_being_installed_means_no_worktree(workspace, monkeypatch):
    _, worktree, _ = workspace

    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", missing)
    assert shared_root(worktree) == worktree


def test_a_git_failure_is_an_error_not_a_guess(tmp_path):
    (tmp_path / ".git").mkdir()  # looks like a repository, but Git rejects it
    with pytest.raises(RuntimeError, match="git rev-parse --git-dir --git-common-dir failed"):
        shared_root(tmp_path)


def test_output_goes_to_the_shared_exports_unless_it_stays_inside_the_project(workspace):
    main, worktree, base = workspace
    report = load_reports(main)[0]
    assert output_directory(worktree, report, "../exports") == base / "exports" / "example"
    assert output_directory(worktree, report, "exports") == worktree / "exports" / "example"


def test_a_worktree_snapshot_reads_the_shared_data_and_names_inputs_like_the_main_checkout(workspace):
    main, worktree, base = workspace
    from_worktree, from_main = SnapshotAdapter(worktree), SnapshotAdapter(main)
    assert from_worktree.root == worktree
    assert from_worktree.input_directory(from_worktree.reports[0]) == base / "data"
    assert from_worktree.source_inputs == from_main.source_inputs == [base / "data" / "data.csv"]
    assert from_worktree.base_dir == from_main.base_dir == base
    assert from_worktree.baseline_root == worktree / ".snapshots"  # tracked-side default stays with the worktree
