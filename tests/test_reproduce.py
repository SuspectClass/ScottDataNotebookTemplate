"""Reproducing a published run: is this the right checkout, rerun with the run's settings, compare."""

import re
import subprocess
from pathlib import Path

import pytest

from flock.reproduce import Facts, check_checkout, checkout_run, main, reproduce
from tests.test_compare import make_folder

COMMIT = "a" * 40
LOCK = "L" * 64
INPUTS = {"a.csv": "1", "b.csv": "2"}


def matching_facts(**changes) -> Facts:
    return Facts(**{"commit": COMMIT, "clean": True, "lock_sha256": LOCK, "inputs": dict(INPUTS), **changes})


def manifest(**changes) -> dict:
    return {"git": {"commit": COMMIT}, "lock_sha256": LOCK, "inputs": dict(INPUTS), **changes}


def test_the_right_checkout_has_nothing_wrong_with_it():
    assert check_checkout(manifest(), matching_facts(), Path("../pulled/novi")) == []


def test_a_different_commit_says_how_to_get_to_the_right_one():
    problems = check_checkout(manifest(), matching_facts(commit="b" * 40), Path("../pulled/novi"))
    assert problems == [f"This checkout is at bbbbbbbb, but the run was made at aaaaaaaa. "
                        f"Run `poetry run poe checkout-run ../pulled/novi` (or `git checkout {COMMIT}`)."]
    assert "not a Git repository" in check_checkout(manifest(), matching_facts(commit=None, clean=None), Path("x"))[0]


def test_uncommitted_changes_a_different_lockfile_and_a_drifted_environment_are_each_reported():
    facts = matching_facts(clean=False, changed=["flock/a.py", "README.md"], lock_sha256="M" * 64,
                           environment_problem="The installed environment does not match poetry.lock (run `poetry sync`)")
    problems = check_checkout(manifest(), facts, Path("x"))
    assert any("uncommitted changes (flock/a.py, README.md)" in p for p in problems)
    assert any("not the run's lockfile (MMMMMMMM here, LLLLLLLL in the run)" in p for p in problems)
    assert any("run `poetry sync`" in p for p in problems)


def test_inputs_that_are_not_the_runs_inputs_are_named():
    facts = matching_facts(inputs={"a.csv": "changed", "c.csv": "3"})
    (problem,) = check_checkout(manifest(), facts, Path("x"))
    assert "changed: a.csv" in problem and "missing here: b.csv" in problem and "not in the run: c.csv" in problem
    (missing,) = check_checkout(manifest(), matching_facts(inputs={}, missing_inputs="no files match novi/**/*"), Path("x"))
    assert "Inputs are missing here: no files match" in missing


@pytest.fixture
def pulled(tmp_path):
    return make_folder(tmp_path / "pulled", git={"commit": COMMIT, "clean": True}, lock_sha256=LOCK, inputs=INPUTS)


def rerun_folder(tmp_path, **changes):
    run = tmp_path / "runs" / "20261130T120000Z-x"
    make_folder(run / "exports", run_id="r2", git={"commit": COMMIT, "clean": True}, lock_sha256=LOCK, inputs=INPUTS, **changes)
    return run


def test_reproduce_reruns_with_the_runs_settings_and_reports_identical_outputs(pulled, tmp_path, adapter, monkeypatch, capsys):
    monkeypatch.setattr("flock.reproduce.gather_facts", lambda _: matching_facts())
    monkeypatch.setattr("flock.compare.mode_label", lambda a, commentary: "demo/commentary-on")
    seen = {}

    def fake_run(**kwargs):
        seen.update(kwargs)
        return rerun_folder(tmp_path)

    assert reproduce(pulled, adapter=adapter, run=fake_run) == 0
    assert seen == {"commentary": True, "publication": ""}  # the manifest's own settings
    output = capsys.readouterr().out
    assert "Rerunning with the run's settings: {'INCLUDE_COMMENTARY': True}" in output
    assert output.rstrip().endswith("Result:               identical")


def test_reproduce_reports_a_difference_with_exit_status_one(pulled, tmp_path, adapter, monkeypatch, capsys):
    monkeypatch.setattr("flock.reproduce.gather_facts", lambda _: matching_facts())
    monkeypatch.setattr("flock.compare.mode_label", lambda a, commentary: "demo/commentary-on")

    def fake_run(**kwargs):
        run = tmp_path / "runs" / "20261130T120000Z-x"
        make_folder(run / "exports", {"report.md": "a different report", "tables/a.tsv": "a\tb\n1\t2\n"}, run_id="r2")
        return run

    assert reproduce(pulled, adapter=adapter, run=fake_run) == 1
    assert re.search(r"Result: +1 different\s*$", capsys.readouterr().out)


def test_reproduce_does_not_run_from_the_wrong_checkout_unless_forced(pulled, tmp_path, adapter, monkeypatch, capsys):
    monkeypatch.setattr("flock.reproduce.gather_facts", lambda _: matching_facts(commit="b" * 40))
    monkeypatch.setattr("flock.compare.mode_label", lambda a, commentary: "demo/commentary-on")
    calls = []

    def fake_run(**kwargs):
        calls.append(kwargs)
        return rerun_folder(tmp_path)

    assert reproduce(pulled, adapter=adapter, run=fake_run) == 2
    assert calls == []  # nothing was run
    assert "a rerun would prove nothing" in capsys.readouterr().err
    assert reproduce(pulled, adapter=adapter, run=fake_run, force=True) == 0
    assert calls == [{"commentary": True, "publication": ""}]
    assert "Rerunning anyway (--force)" in capsys.readouterr().err


def test_the_command_refuses_a_folder_that_is_not_a_sealed_run(tmp_path, capsys):
    (tmp_path / "plain").mkdir()
    assert main(["run", str(tmp_path / "plain")]) == 2
    assert "Not a sealed exports folder" in capsys.readouterr().err


# -- checkout-run, against a throwaway repository ---------------------------------------------------


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root,
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "f.txt").write_text("one")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    first = git(root, "rev-parse", "HEAD")
    (root / "f.txt").write_text("two")
    git(root, "commit", "-q", "-am", "second")
    return root, first


def baseline_at(tmp_path, commit):
    return make_folder(tmp_path / "pulled", git={"commit": commit, "clean": True})


def test_checkout_run_moves_to_the_runs_commit_and_syncs_the_environment(repo, tmp_path, capsys):
    root, first = repo
    synced = []
    assert checkout_run(baseline_at(tmp_path, first), root=root, sync=synced.append) == 0
    assert git(root, "rev-parse", "HEAD") == first and (root / "f.txt").read_text() == "one"
    assert synced == [root]
    assert "git switch -" in capsys.readouterr().out


def test_checkout_run_when_already_there_only_syncs(repo, tmp_path, capsys):
    root, _ = repo
    synced = []
    assert checkout_run(baseline_at(tmp_path, git(root, "rev-parse", "HEAD")), root=root, sync=synced.append) == 0
    assert synced == [root] and "Already at" in capsys.readouterr().out


def test_checkout_run_refuses_to_move_with_uncommitted_changes(repo, tmp_path, capsys):
    root, first = repo
    (root / "f.txt").write_text("edited and not committed")
    synced = []
    assert checkout_run(baseline_at(tmp_path, first), root=root, sync=synced.append) == 2
    assert (root / "f.txt").read_text() == "edited and not committed" and synced == []
    assert "commit or stash" in capsys.readouterr().err


def test_checkout_run_reports_a_commit_that_is_nowhere(repo, tmp_path, capsys):
    root, _ = repo
    assert checkout_run(baseline_at(tmp_path, "c" * 40), root=root, sync=lambda r: None) == 2
    assert "is not in this repository or its origin" in capsys.readouterr().err
