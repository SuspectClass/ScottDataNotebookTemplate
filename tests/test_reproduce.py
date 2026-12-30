"""Reproducing a published run: is this the right checkout, rerun with the run's settings, compare."""

import re
import json
import subprocess
import tempfile
from pathlib import Path

import pytest

from notebook_project.reproduce import Facts, check_checkout, checkout_run, gather_facts, main, reproduce
from civic_notebook_tools.provenance.run_manifest import file_digest
from civic_notebook_tools.storage.base import StorageError
from tests.test_compare import make_folder

COMMIT = "a" * 40
LOCK = "L" * 64
INPUTS = {"a.csv": "1", "b.csv": "2"}


def matching_facts(**changes) -> Facts:
    return Facts(**{"commit": COMMIT, "clean": True, "lock_sha256": LOCK, "inputs": dict(INPUTS), **changes})


def manifest(**changes) -> dict:
    return {"git": {"commit": COMMIT}, "lock_sha256": LOCK, "inputs": dict(INPUTS), **changes}


def test_the_right_checkout_has_nothing_wrong_with_it():
    assert check_checkout(manifest(), matching_facts(), Path("../pulled/demo")) == []


def test_a_different_commit_says_how_to_get_to_the_right_one():
    problems = check_checkout(manifest(), matching_facts(commit="b" * 40), Path("../pulled/demo"))
    assert problems == [f"This checkout is at bbbbbbbb, but the run was made at aaaaaaaa. "
                        f"Run `poetry run poe checkout-run ../pulled/demo` (or `git checkout {COMMIT}`)."]
    assert "not a Git repository" in check_checkout(manifest(), matching_facts(commit=None, clean=None), Path("x"))[0]


def test_uncommitted_changes_a_different_lockfile_and_a_drifted_environment_are_each_reported():
    facts = matching_facts(clean=False, changed=["src/a.py", "README.md"], lock_sha256="M" * 64,
                           environment_problem="The installed environment does not match poetry.lock (run `poetry sync`)")
    problems = check_checkout(manifest(), facts, Path("x"))
    assert any("uncommitted changes (src/a.py, README.md)" in p for p in problems)
    assert any("not the run's lockfile (MMMMMMMM here, LLLLLLLL in the run)" in p for p in problems)
    assert any("run `poetry sync`" in p for p in problems)


def test_inputs_that_are_not_the_runs_inputs_are_named():
    facts = matching_facts(inputs={"a.csv": "changed", "b.csv": "2"})
    (problem,) = check_checkout(manifest(), facts, Path("x"))
    assert "changed: a.csv" in problem
    (missing,) = check_checkout(manifest(), matching_facts(inputs={}, missing_inputs="a.csv, b.csv under data"), Path("x"))
    assert "Inputs are missing here: a.csv, b.csv under data" in missing


def test_only_the_inputs_the_manifest_names_are_looked_at(adapter):
    data = adapter.root.parent / "data"
    data.mkdir()
    (data / "a.csv").write_text("a")
    (data / "unrelated.csv").write_text("not read by the run")
    (data / "b.csv").write_text("b")
    wanted = {"a.csv": file_digest(data / "a.csv"), "gone.csv": "0" * 64}
    facts = gather_facts(adapter, {"inputs": wanted})
    assert facts.inputs == {"a.csv": wanted["a.csv"]}
    assert facts.missing_inputs is not None and "gone.csv" in facts.missing_inputs


@pytest.fixture
def pulled(tmp_path):
    return make_folder(tmp_path / "pulled", git={"commit": COMMIT, "clean": True}, lock_sha256=LOCK, inputs=INPUTS)


PARAMETERS = {"VALUE": 1}


def rerun_folder(tmp_path, **changes):
    return make_folder(tmp_path / "rerun", run_id="r2", git={"commit": COMMIT, "clean": True}, lock_sha256=LOCK,
                       inputs=INPUTS, **changes)


def test_reproduce_reruns_with_the_runs_settings_and_reports_identical_outputs(pulled, tmp_path, adapter, monkeypatch, capsys):
    monkeypatch.setattr("notebook_project.reproduce.gather_facts", lambda *_: matching_facts())
    seen = {}

    def fake_run(root, **kwargs):
        seen.update(kwargs)
        return rerun_folder(tmp_path)

    assert reproduce(pulled, project_root=adapter.root, adapter=adapter, run=fake_run) == 0
    assert (seen["config"], seen["report_id"], seen["parameters"]) == ("config/reports.toml", "demo", PARAMETERS)  # the manifest's own
    assert seen["output_root"].parent == Path(tempfile.gettempdir())  # under TMPDIR, not the project
    assert not seen["output_root"].exists() and "input_root" not in seen  # identical: deleted
    output = capsys.readouterr().out
    assert "Rerunning with the run's settings: {'VALUE': 1}" in output
    assert output.rstrip().endswith("Result:               identical")
    assert str(tmp_path / "rerun") not in output  # it is not pointed at once it is deleted


def test_reproduce_reports_a_difference_with_exit_status_one(pulled, tmp_path, adapter, monkeypatch, capsys):
    monkeypatch.setattr("notebook_project.reproduce.gather_facts", lambda *_: matching_facts())

    def fake_run(root, **kwargs):
        return make_folder(tmp_path / "rerun", {"report.md": "a different report", "tables/a.tsv": "a\tb\n1\t2\n"}, run_id="r2")

    assert reproduce(pulled, project_root=adapter.root, adapter=adapter, run=fake_run) == 1
    assert re.search(r"Result: +1 different\s*$", capsys.readouterr().out)


def test_reproduce_does_not_run_from_the_wrong_checkout_unless_forced(pulled, tmp_path, adapter, monkeypatch, capsys):
    monkeypatch.setattr("notebook_project.reproduce.gather_facts", lambda *_: matching_facts(commit="b" * 40))
    calls = []

    def fake_run(root, **kwargs):
        calls.append(kwargs["parameters"])
        return rerun_folder(tmp_path)

    assert reproduce(pulled, project_root=adapter.root, adapter=adapter, run=fake_run) == 2
    assert calls == []  # nothing was run
    assert "a rerun would prove nothing" in capsys.readouterr().err
    assert reproduce(pulled, project_root=adapter.root, adapter=adapter, run=fake_run, force=True) == 0
    assert calls == [PARAMETERS]
    assert "Rerunning anyway (--force)" in capsys.readouterr().err


def test_the_command_refuses_a_folder_that_is_not_a_sealed_run(tmp_path, capsys):
    (tmp_path / "plain").mkdir()
    assert main(["--project-root", str(tmp_path), "run", str(tmp_path / "plain")]) == 2
    assert "Not a sealed exports folder" in capsys.readouterr().err


def test_keep_or_a_difference_leaves_the_rerun_and_says_where(pulled, tmp_path, adapter, monkeypatch, capsys):
    monkeypatch.setattr("notebook_project.reproduce.gather_facts", lambda *_: matching_facts())
    outputs = []

    def fake_run(root, **kwargs):
        outputs.append(kwargs["output_root"])
        return rerun_folder(tmp_path / str(len(outputs)))

    assert reproduce(pulled, project_root=adapter.root, adapter=adapter, run=fake_run, keep=True) == 0
    assert outputs[0].is_dir() and f"Kept: the rerun {outputs[0]}" in capsys.readouterr().out


# -- the data a publication names -------------------------------------------------------------------


@pytest.fixture
def pointed(tmp_path, adapter, monkeypatch):
    """A pulled publication naming its data, with a fake download; facts are those of the data folder read."""
    data = adapter.root.parent / "data"
    data.mkdir()
    (data / "a.csv").write_text("a")
    inputs = {"a.csv": file_digest(data / "a.csv")}
    baseline = make_folder(tmp_path / "published", git={"commit": COMMIT, "clean": True}, lock_sha256=LOCK, inputs=inputs)
    (baseline / "publication.json").write_text(json.dumps({"data": {"url": "published/data"}}))
    downloads = []

    def fetch(url, destination, **_):
        downloads.append((url, destination))
        destination.mkdir(exist_ok=True)
        (destination / "a.csv").write_text("a")

    monkeypatch.setattr("notebook_project.reproduce.fetch_data", fetch)
    monkeypatch.setattr("notebook_project.reproduce.gather_facts", lambda adapter, manifest: matching_facts(inputs=manifest["inputs"]))
    seen = {}

    def run(root, **kwargs):
        seen.update(kwargs)
        return make_folder(tmp_path / "rerun", run_id="r2", git={"commit": COMMIT, "clean": True}, lock_sha256=LOCK, inputs=inputs)

    return baseline, run, downloads, seen


def test_the_data_a_publication_names_is_downloaded_read_and_deleted(pointed, adapter):
    baseline, run, downloads, seen = pointed
    assert reproduce(baseline, project_root=adapter.root, adapter=adapter, run=run) == 0
    ((url, folder),) = downloads
    assert url == "published/data" and seen["input_root"] == folder and not folder.exists()


def test_an_input_root_is_read_and_nothing_is_downloaded(pointed, adapter):
    baseline, run, downloads, seen = pointed
    mine = adapter.root.parent / "data"
    assert reproduce(baseline, project_root=adapter.root, adapter=adapter, run=run, input_root=mine) == 0
    assert downloads == [] and seen["input_root"] == mine and (mine / "a.csv").is_file()


def test_a_failed_download_falls_back_to_matching_local_data_only_where_allowed(pointed, adapter, monkeypatch, capsys):
    baseline, run, _, seen = pointed

    def fail(*_, **__):
        raise StorageError("not signed in")

    monkeypatch.setattr("notebook_project.reproduce.fetch_data", fail)
    assert reproduce(baseline, project_root=adapter.root, adapter=adapter, run=run, local_fallback=False) == 2
    assert seen == {} and "Give --input-root" in capsys.readouterr().err
    assert reproduce(baseline, project_root=adapter.root, adapter=adapter, run=run) == 0
    assert "input_root" not in seen and "not that the publication stands on its own" in capsys.readouterr().err
    seen.clear()
    (adapter.root.parent / "data" / "a.csv").write_text("changed")
    assert reproduce(baseline, project_root=adapter.root, adapter=adapter, run=run) == 2
    assert seen == {}


def test_nothing_is_downloaded_for_a_checkout_that_is_refused(pointed, adapter, monkeypatch):
    baseline, run, downloads, _ = pointed
    monkeypatch.setattr("notebook_project.reproduce.gather_facts", lambda *_: matching_facts(commit="b" * 40, inputs={}))
    assert reproduce(baseline, project_root=adapter.root, adapter=adapter, run=run) == 2
    assert downloads == []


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


def test_checkout_run_moves_to_the_runs_commit_and_installs_what_is_missing(repo, tmp_path, capsys):
    root, first = repo
    installed, synced = [], []
    assert checkout_run(baseline_at(tmp_path, first), root=root, sync=synced.append, install=installed.append) == 0
    assert git(root, "rev-parse", "HEAD") == first and (root / "f.txt").read_text() == "one"
    assert installed == [root] and synced == []  # a sync would remove optional groups for nothing
    assert "git switch -" in capsys.readouterr().out


def test_checkout_run_checks_the_environment_after_installing(repo, monkeypatch, tmp_path):
    root, _ = repo
    steps = []
    monkeypatch.setattr("notebook_project.reproduce.require_locked_environment", lambda root: steps.append("check"))
    baseline = baseline_at(tmp_path, git(root, "rev-parse", "HEAD"))
    assert checkout_run(baseline, root=root, sync=lambda r: steps.append("sync"),
                        install=lambda r: steps.append("install")) == 0
    assert steps == ["install", "check"]  # checked first, a version the install would fix would cause a sync


def test_checkout_run_syncs_with_a_warning_when_the_environment_disagrees_with_the_lock(repo, tmp_path, capsys,
                                                                                         monkeypatch):
    root, _ = repo

    def drifted(root):
        raise RuntimeError("The installed environment does not match poetry.lock:\n  extra 1.0")

    monkeypatch.setattr("notebook_project.reproduce.require_locked_environment", drifted)
    installed, synced = [], []
    baseline = baseline_at(tmp_path, git(root, "rev-parse", "HEAD"))
    assert checkout_run(baseline, root=root, sync=synced.append, install=installed.append) == 0
    out = capsys.readouterr().out
    assert installed == [root] and synced == [root]
    assert "Already at" in out and "extra 1.0" in out and "removes optional groups such as storage" in out


def test_checkout_run_refuses_to_move_with_uncommitted_changes(repo, tmp_path, capsys):
    root, first = repo
    (root / "f.txt").write_text("edited and not committed")
    synced = []
    assert checkout_run(baseline_at(tmp_path, first), root=root, sync=synced.append, install=synced.append) == 2
    assert (root / "f.txt").read_text() == "edited and not committed" and synced == []
    assert "commit or stash" in capsys.readouterr().err


def test_checkout_run_reports_a_commit_that_is_nowhere(repo, tmp_path, capsys):
    root, _ = repo
    assert checkout_run(baseline_at(tmp_path, "c" * 40), root=root, sync=lambda r: None) == 2
    assert "is not in this repository or its origin" in capsys.readouterr().err


def test_a_run_made_without_git_is_refused_with_a_reason(tmp_path, capsys):
    (tmp_path / "manifest.json").write_text('{"git": {"commit": null}, "inputs": {}}')
    facts = Facts(commit=None, clean=None)
    problems = check_checkout({"git": {"commit": None}, "inputs": {}}, facts, tmp_path)
    assert any("records no Git commit" in problem for problem in problems)
    assert checkout_run(tmp_path, root=tmp_path, sync=lambda root: None) == 2
    assert "nothing to check out" in capsys.readouterr().err
