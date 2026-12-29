"""`build-and-publish` and `reproduce-published`, with the steps they run faked."""
import json
from pathlib import Path

import pytest

from notebook_project import publish_cli
from notebook_project.storage.guide import reproduce_section

COMMIT = "a" * 40


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    (root / "config" / "reports.toml").write_text(
        ''.join(f'[reports.{name}]\nsource = "a.py"\nslug = "{name}"\ntitle = "{name}"\ninput_root = "../data"\n'
                'required_templates = []\n' for name in ("one", "two")) +
        '[locations.first]\nurl = "published/first"\nmode = "update"\nreport = "one"\n'
        '[locations.drive]\nurl = "gdrive:abc"\nmode = "update"\nreport = "two"\n')
    state = {"clean": True, "commit": COMMIT, "changed_files": []}
    monkeypatch.setattr(publish_cli, "git_state", lambda root: state)
    monkeypatch.setattr(publish_cli, "require_locked_environment", lambda root: None)
    calls, codes = [], {}

    def step(name):
        def run(argv):
            calls.append((name, argv))
            if name == "publications" and "pull" in argv:
                pulled = Path(argv[argv.index("--to") + 1])
                pulled.mkdir(parents=True, exist_ok=True)
                (pulled / "manifest.json").write_text(json.dumps({"git": {"commit": COMMIT}}))
            return codes.get(name, 0)
        return run

    monkeypatch.setattr(publish_cli.cli, "main", step("cli"))
    monkeypatch.setattr(publish_cli.publications_cli, "main", step("publications"))

    def fake_reproduce(baseline, **options):
        calls.append(("reproduce", options))
        return codes.get("reproduce", 0)

    monkeypatch.setattr(publish_cli.reproduce, "reproduce", fake_reproduce)
    return root, calls, codes, state


def run(root, command, *args):
    return publish_cli.main([command, "--project-root", str(root), *args])


def names(calls):
    return [name for name, _ in calls]


def test_the_locations_report_is_cleaned_built_and_pushed(project):
    root, calls, _, _ = project
    assert run(root, "build-and-publish", "--to", "first") == 0
    assert names(calls) == ["cli", "cli", "publications", "publications"]
    assert "clean-exports" in calls[0][1] and "execute" in calls[1][1]
    assert all(argv[argv.index("--report") + 1] == "one" for _, argv in calls)
    assert calls[2][1][-3:] == ["push", "--to", "first"] and calls[3][1][-3:] == ["verify", "--at", "first"]


def test_skip_build_only_pushes_and_a_dry_run_runs_nothing(project, capsys):
    root, calls, _, state = project
    assert run(root, "build-and-publish", "--to", "first", "--dry-run", "--check-reproduce") == 0
    assert calls == [] and "would run: reproduce-published (report one, location first)" in capsys.readouterr().out
    state["clean"] = False
    assert run(root, "build-and-publish", "--to", "first", "--skip-build") == 0
    assert names(calls) == ["publications", "publications"]


@pytest.mark.parametrize("args, text", [
    ((), "No location given"),
    (("--to", "nowhere"), "Unknown location"),
    (("--to", "./folder"), "Which report?"),
    (("--to", "first", "--report", "two"), "holds the report 'one'"),
    (("--to", "drive"), "Google Drive needs"),
])
def test_problems_are_found_before_anything_is_deleted(project, monkeypatch, capsys, args, text):
    root, calls, _, _ = project
    monkeypatch.setattr(publish_cli, "google_ready", lambda: False)
    assert run(root, "build-and-publish", *args) == 2
    assert calls == [] and text in capsys.readouterr().err


def test_an_unclean_tree_stops_before_anything_is_deleted(project, capsys):
    root, calls, _, state = project
    state.update(clean=False, changed_files=["a.py"])
    assert run(root, "build-and-publish", "--to", "first") == 2
    assert calls == [] and "not clean" in capsys.readouterr().err


def test_a_failing_step_stops_the_rest(project, capsys):
    root, calls, codes, _ = project
    codes["cli"] = 2
    assert run(root, "build-and-publish", "--to", "first", "--check-reproduce") == 2
    assert names(calls) == ["cli"] and "stopped at clean-exports" in capsys.readouterr().err


def test_an_identical_publication_leaves_nothing_behind_and_keep_or_dir_are_passed_on(project, tmp_path):
    root, calls, _, _ = project
    assert run(root, "reproduce-published", "--from", "first", "--dir", str(tmp_path / "pulled")) == 0
    assert not (tmp_path / "pulled").exists()
    options = calls[-1][1]
    assert options["local_fallback"] is False and options["force"] is False
    assert options["data_to"] == (tmp_path / "pulled-data").resolve()
    assert run(root, "reproduce-published", "--from", "first", "--dir", str(tmp_path / "kept"), "--keep") == 0
    assert (tmp_path / "kept" / "manifest.json").is_file() and calls[-1][1]["keep"] is True


def test_another_commit_is_rerun_with_a_note_and_a_difference_is_kept(project, tmp_path, capsys):
    root, calls, codes, state = project
    state["commit"] = "b" * 40
    codes["reproduce"] = 1
    assert run(root, "reproduce-published", "--from", "first", "--dir", str(tmp_path / "pulled")) == 1
    assert calls[-1][1]["force"] is True and (tmp_path / "pulled").is_dir()
    assert "This checkout was not moved" in capsys.readouterr().err


def test_the_guide_has_no_section_without_a_publication():
    assert reproduce_section("", "reproduce-v1") == ""
    text = reproduce_section("gdrive:1AbC/publication.json", "reproduce-v1")
    assert text.startswith("### Reproducibility check")
    assert "sh -s -- reproduce-v1 'gdrive:1AbC/publication.json'" in text


def test_the_input_data_is_published_before_the_report(project, monkeypatch):
    root, calls, codes, _ = project
    config = root / "config" / "reports.toml"
    config.write_text(config.read_text().replace('report = "one"\n', 'report = "one"\ndata = "inputs"\n')
                      + '[locations.inputs]\nurl = "published/inputs"\nmode = "update"\n')

    def data(argv):
        calls.append(("data", argv))
        return codes.get("data", 0)

    monkeypatch.setattr(publish_cli.data_cli, "main", data)
    assert run(root, "build-and-publish", "--to", "first", "--yes") == 0
    assert names(calls) == ["cli", "cli", "data", "publications", "publications"]
    assert calls[2][1][-4:] == ["push", "--to", "inputs", "--yes"]
    calls.clear()
    codes["data"] = 1  # data that is not published stops the report push
    assert run(root, "build-and-publish", "--to", "first") == 1
    assert names(calls) == ["cli", "cli", "data"] and "--yes" not in calls[2][1]
