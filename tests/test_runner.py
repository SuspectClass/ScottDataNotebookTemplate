import json

import pytest
from pathlib import Path
from notebook_project.config import load_report, relative_path
from civic_notebook_tools.snapshot import runner as baseline_runner
from notebook_project import runner
from civic_notebook_tools.provenance.input_files import InputFiles
from civic_notebook_tools.provenance.run_manifest import RUN, SCHEMA_VERSION, read_manifest
from notebook_project.snapshot_adapter import SnapshotAdapter
from notebook_project.runner import clean_exports, execute, materialize


@pytest.fixture
def root(sample_root):
    return sample_root


def test_materialize_preserves_tags_and_refuses_overwrite(root, tmp_path):
    import nbformat
    destination = tmp_path / "local.ipynb"
    materialize(root / "notebooks/example_report.py", destination)
    notebook = nbformat.read(destination, as_version=4)
    tags = [tag for cell in notebook.cells for tag in cell.metadata.get("tags", [])]
    assert "parameters" in tags and "markdown-template:overview" in tags
    assert all(not c.get("outputs") for c in notebook.cells)
    assert notebook.metadata.kernelspec.name == "python3"  # named here, since the tracked .py does not carry it
    with pytest.raises(FileExistsError):
        materialize(root / "notebooks/example_report.py", destination)


def test_a_missing_input_fails_in_the_notebook_with_the_names_and_what_the_directory_holds(root, fake_kernel, tmp_path):
    empty = tmp_path / "nothing-here"
    empty.mkdir()
    (empty / "other.csv").write_text("x")
    with pytest.raises(FileNotFoundError, match="voters.csv.*other.csv"):
        execute(root, input_root=empty, output_root=tmp_path / "out", skip_git=True)
    assert read_manifest(tmp_path / "out" / "synthetic-voting")["status"] == "failed"  # a failed run, not a silent one


def test_output_cannot_overlap_inputs(root, inputs):
    with pytest.raises(ValueError, match="must not contain each other"):
        execute(root, input_root=inputs, output_root=inputs / "exports")


def test_unknown_parameter_is_an_error(root):
    with pytest.raises(ValueError, match="the notebook does not have"):
        execute(root, parameters={"TYPO": 42})


@pytest.mark.parametrize("path", ["../escape", "/absolute", "a/../b", "a\\b"])
def test_unsafe_config_paths(path):
    with pytest.raises(ValueError):
        relative_path(path)


def test_duplicate_report_destinations(root, tmp_path):
    config = tmp_path / "reports.toml"
    original = (root / "config/reports.toml").read_text().split("[locations")[0]
    config.write_text(original + "\n" + original.replace("[reports.synthetic-voting", "[reports.other"))
    with pytest.raises(ValueError, match="Duplicate"):
        load_report(root, str(config))


def test_an_earlier_registry_that_lists_outputs_still_loads_and_the_lists_are_ignored(root, tmp_path):
    config = tmp_path / "reports.toml"
    original = (root / "config/reports.toml").read_text().split("[locations")[0]
    config.write_text(original.replace('required_templates', 'required_tables = ["x"]\nrequired_artifacts = ["y"]\nrequired_templates', 1))
    assert load_report(root, str(config)).report_files[0] == "synthetic-voting.md"


def test_a_report_names_its_own_files_from_the_slug_and_lists_no_figures_or_tables(root):
    report = load_report(root)
    assert report.report_files == ["synthetic-voting.md", "synthetic-voting.docx",
                                   "synthetic-voting-data-and-methods.md", "synthetic-voting-data-and-methods.docx"]
    assert not hasattr(report, "required_artifacts") and not hasattr(report, "required_tables")


def test_kernel_rejects_external_network():
    from civic_notebook_tools.snapshot.kernel import local_address
    local_address(("127.0.0.1", 5555))
    local_address(("::1", 5555))
    with pytest.raises(OSError, match="Offline"):
        local_address(("example.org", 443))


def test_input_root_may_leave_the_project_but_not_be_absolute(root, tmp_path):
    from notebook_project.config import location_path
    assert location_path("../data").as_posix() == "../data"
    for bad in ("", "/data", "a\\b"):
        with pytest.raises(ValueError):
            location_path(bad)
    config = (root / "config/reports.toml").read_text()
    original = 'input_root = "examples/data"'
    assert original in config
    (tmp_path / "config").mkdir()
    (tmp_path / "config/reports.toml").write_text(config.replace(original, 'input_root = "../data"'))
    assert load_report(tmp_path).input_root == "../data"
    (tmp_path / "config/reports.toml").write_text(config.replace(original, 'input_root = "/data"'))
    with pytest.raises(ValueError, match="relative directory"):
        load_report(tmp_path)


def test_expand_inputs_handles_names_patterns_and_missing_files(tmp_path):
    from notebook_project.config import expand_inputs
    (tmp_path / "a").mkdir()
    (tmp_path / "top.csv").write_text("1")
    (tmp_path / "a/one.csv").write_text("1")
    (tmp_path / "a/two.csv").write_text("2")
    (tmp_path / "a/skip.txt").write_text("3")
    assert [p.name for p in expand_inputs(tmp_path, ["top.csv", "a/*.csv", "**/*.csv"])] == ["one.csv", "two.csv", "top.csv"]
    for missing in ("nope.csv", "a/*.json", "a"):  # a directory is not an input
        with pytest.raises(FileNotFoundError, match="Required input is missing"):
            expand_inputs(tmp_path, [missing])


@pytest.fixture
def fake_kernel(monkeypatch):
    """Stand in for the kernel and the notebook's last cell: ``state["files"]`` is what the report writes."""
    state = {"files": {"synthetic-voting.md": "report"}, "fail": None, "calls": []}

    def run_notebook(source, destination, *, parameters, **kwargs):
        state["calls"].append({"cwd": kwargs.get("cwd"), "parameters": parameters, "progress": kwargs.get("progress_bar"),
                               "language": kwargs.get("language")})
        # The sample notebook reads its two inputs through InputFiles, which records them in the exports.
        files = InputFiles(parameters["INPUT_ROOT"], parameters["OUTPUT_ROOT"])
        files.file("voters.csv"), files.file("participation.csv")
        # What Papermill leaves behind, even when a cell fails: the executed notebook and the parameters it was given.
        Path(destination).write_text(json.dumps({"cells": [], "metadata": {"papermill": {"parameters": parameters}}}))
        if state["fail"]:
            raise RuntimeError(state["fail"])

    def export(self, executed, mirror):
        for name, text in state["files"].items():
            target = self.exports_directory(mirror) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)

    monkeypatch.setattr(baseline_runner.pm, "execute_notebook", run_notebook)
    monkeypatch.setattr(SnapshotAdapter, "export_report", export)
    return state


@pytest.fixture
def fake_run(root, inputs, tmp_path, fake_kernel):
    """Run the report with a fake kernel: ``fake_run.state["files"]`` sets what the exporter writes."""
    out = tmp_path / "out"

    def run(**kwargs):
        return execute(root, input_root=inputs, output_root=out, skip_git=True, **kwargs)

    run.state, run.out = fake_kernel, out
    return run


def test_a_notebook_that_ended_without_writing_its_report_fails_the_run(root, tmp_path):
    adapter = SnapshotAdapter(root)
    report = adapter.reports[0]
    mirror = adapter.make_mirror(tmp_path / "mirror")
    exports = adapter.exports_directory(mirror)
    executed = tmp_path / f"{report.id}.ipynb"
    with pytest.raises(RuntimeError, match="did not write the report.*session.write"):
        adapter.export_report(executed, mirror)
    for name in report.report_files:
        (exports / name).parent.mkdir(parents=True, exist_ok=True)
        (exports / name).write_text("x")
    (exports / report.report_files[0]).write_text("")  # present but empty counts as missing
    with pytest.raises(RuntimeError, match=report.report_files[0]):
        adapter.export_report(executed, mirror)
    (exports / report.report_files[0]).write_text("x")
    adapter.export_report(executed, mirror)


def test_a_run_writes_its_outputs_in_place_with_a_complete_manifest(fake_run, inputs, root):
    fake_run.state["files"] = {"synthetic-voting.md": "report", "tables/t.tsv": "a\tb\n", "media/p.png": "png"}
    destination = fake_run()
    assert destination == fake_run.out.resolve() / "synthetic-voting"
    manifest = json.loads((destination / "manifest.json").read_text())
    assert (manifest["schema_version"], manifest["kind"]) == (SCHEMA_VERSION, RUN)
    assert manifest["status"] == "complete" and sorted(manifest["artifacts"]) == ["media/p.png", "synthetic-voting.md", "tables/t.tsv"]
    assert manifest["git"]["note"] == "skipped (--no-git)"
    assert set(manifest["inputs"]) >= {"voters.csv", "participation.csv"}
    assert not {"source", "notebooks"} & set(manifest)  # no code hashes, no notebook copies
    assert sorted(p.name for p in destination.iterdir()) == ["manifest.json", "media", "synthetic-voting.md", "tables"]
    assert fake_run.state["calls"][0]["cwd"] == str(root.resolve())
    assert fake_run.state["calls"][0]["parameters"]["OUTPUT_ROOT"] != str(destination)  # scratch, not the real directory
    assert fake_run.state["calls"][0]["parameters"]["AUTOMATED_RUN"] is True
    assert fake_run.state["calls"][0]["language"] == "python"  # the tracked source need not carry a kernelspec
    assert manifest["environment_matches_lock"] is True and "packages" not in manifest


def test_the_manifest_records_the_settings_the_run_used(fake_run):
    destination = fake_run(parameters={"FOCUS_ELECTION": "2024-11-05"})
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["parameters"]["FOCUS_ELECTION"] == "2024-11-05"  # the declared defaults with the override applied
    assert set(manifest["parameters"]) >= {"ELECTIONS", "FOCUS_ELECTION"}
    injected = fake_run.state["calls"][0]["parameters"]  # what the notebook was given, reserved names included
    assert injected["FOCUS_ELECTION"] == "2024-11-05" and injected["REPORT_ID"] == "synthetic-voting"


def test_the_manifest_holds_what_another_person_needs_to_rerun_it_and_no_absolute_paths(fake_run):
    from civic_notebook_tools.provenance.seal import absolute_paths
    manifest = json.loads((fake_run() / "manifest.json").read_text())
    assert absolute_paths(manifest) == []  # it describes the run, not the machine
    assert {"execution_parameters", "execution", "packages"}.isdisjoint(manifest)
    assert manifest["report_contract"]["id"] == "synthetic-voting" and manifest["report_config"] == "config/reports.toml"
    assert manifest["lock_sha256"] and manifest["python"] and manifest["platform"] and "pandoc" in manifest
    assert manifest["git"]["note"] == "skipped (--no-git)" and set(manifest["inputs"]) >= {"voters.csv"}


def test_a_drifted_environment_stops_the_run_before_it_starts(fake_run, monkeypatch):
    def drifted(root):
        raise RuntimeError("The installed environment does not match poetry.lock (run `poetry sync`)")

    monkeypatch.setattr(runner, "require_locked_environment", drifted)
    with pytest.raises(RuntimeError, match="poetry sync"):
        fake_run()
    assert fake_run.state["calls"] == [] and not fake_run.out.exists()
    destination = fake_run(check_lock=False)  # the explicit opt-out
    assert json.loads((destination / "manifest.json").read_text())["environment_matches_lock"] is None


def test_a_rerun_replaces_its_own_files_and_leaves_other_files_alone(fake_run):
    fake_run.state["files"] = {"synthetic-voting.md": "one", "media/old.png": "x"}
    destination = fake_run()
    fake_run.state["files"] = {"synthetic-voting.md": "two", "media/new.png": "y"}
    fake_run()
    assert (destination / "synthetic-voting.md").read_text() == "two"
    assert not (destination / "media/old.png").exists() and (destination / "media/new.png").exists()
    assert json.loads((destination / "manifest.json").read_text())["status"] == "complete"
    (destination / "notes.txt").write_text("mine")
    fake_run()
    manifest = json.loads((destination / "manifest.json").read_text())
    assert (destination / "notes.txt").read_text() == "mine"
    assert manifest["status"] == "mixed" and "notes.txt" in manifest["mixed_reason"]


def test_a_failed_run_keeps_the_earlier_files_and_marks_the_manifest_failed(fake_run):
    destination = fake_run()
    fake_run.state["fail"] = "cell exploded"
    with pytest.raises(RuntimeError, match="cell exploded"):
        fake_run()
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "failed" and manifest["failure"]["message"] == "cell exploded"
    assert (destination / "synthetic-voting.md").read_text() == "report"  # the earlier run's file
    assert (destination / "failed-run/executed.ipynb").is_file()
    fake_run.state["fail"] = None
    fake_run()
    assert json.loads((destination / "manifest.json").read_text())["status"] == "complete"
    assert not (destination / "failed-run").exists()


def test_a_first_run_that_fails_leaves_a_failed_manifest_and_no_report_files(fake_run):
    fake_run.state["fail"] = "boom"
    with pytest.raises(RuntimeError):
        fake_run()
    destination = fake_run.out.resolve() / "synthetic-voting"
    assert sorted(p.name for p in destination.iterdir()) == ["failed-run", "manifest.json"]
    assert json.loads((destination / "manifest.json").read_text())["status"] == "failed"


def test_a_figure_written_outside_a_full_run_marks_the_directory_mixed(fake_run):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from civic_notebook_tools.authoring.figures import FigureManager
    destination = fake_run()
    figure, axis = plt.subplots()
    axis.set_title("Figure 1. A title")
    FigureManager(export_dir=destination).render(figure, "plot", alt_text="alt")
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "mixed" and "plot.png" in manifest["mixed_reason"]


def test_runs_warn_once_when_the_tree_is_not_clean_or_has_no_git(root, inputs, tmp_path, fake_kernel, monkeypatch, capsys):
    state = {"commit": "a" * 40, "clean": False, "changed_files": ["src/x.py"]}
    monkeypatch.setattr("civic_notebook_tools.snapshot.adapter.read_git_state", lambda root, skip=False: state)
    execute(root, input_root=inputs, output_root=tmp_path / "out")
    assert capsys.readouterr().err.count("unclean working tree (1 changed file(s): src/x.py)") == 1
    state.update(commit=None, clean=None, note="not a Git repository", changed_files=[])
    execute(root, input_root=inputs, output_root=tmp_path / "out")
    assert capsys.readouterr().err.count("no Git revision recorded (not a Git repository)") == 1


def test_the_manifest_records_the_git_state_the_run_started_from(root, inputs, tmp_path, fake_kernel, monkeypatch):
    state = {"commit": "a" * 40, "clean": True, "changed_files": []}
    monkeypatch.setattr("civic_notebook_tools.snapshot.adapter.read_git_state", lambda root, skip=False: dict(state))
    fake_kernel["files"] = {"synthetic-voting.md": "report"}
    destination = execute(root, input_root=inputs, output_root=tmp_path / "out")
    assert json.loads((destination / "manifest.json").read_text())["git"]["commit"] == "a" * 40


def test_the_manifest_is_never_complete_while_the_files_are_being_replaced(fake_run, monkeypatch):
    destination = fake_run()
    real_publish, seen = runner.publish_files, {}

    def watching(produced_dir, destination, previous):
        manifest = json.loads((destination / "manifest.json").read_text())
        seen.update(status=manifest["status"], failure=manifest["failure"]["error_type"])
        return real_publish(produced_dir, destination, previous)

    monkeypatch.setattr(runner, "publish_files", watching)
    fake_run()
    assert seen == {"status": "failed", "failure": "PublishNotFinished"}
    assert json.loads((destination / "manifest.json").read_text())["status"] == "complete"


def test_a_failure_or_a_kill_while_publishing_leaves_a_failed_manifest(fake_run, monkeypatch):
    destination = fake_run()

    def partway(produced_dir, destination, previous):
        (destination / "synthetic-voting.md").write_text("half written")
        raise OSError("disk full")

    monkeypatch.setattr(runner, "publish_files", partway)
    with pytest.raises(OSError, match="disk full"):
        fake_run()
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "failed" and manifest["failure"]["message"] == "disk full"

    def interrupted(produced_dir, destination, previous):
        raise KeyboardInterrupt  # not an Exception: nothing after it, such as a handler, runs

    fake_run.state["files"] = {"synthetic-voting.md": "newer"}
    monkeypatch.setattr(runner, "publish_files", interrupted)
    with pytest.raises(KeyboardInterrupt):
        fake_run()
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "failed" and manifest["failure"]["error_type"] == "PublishNotFinished"


def test_a_manifest_is_not_written_over_files_that_do_not_match_it(fake_run, monkeypatch):
    destination = fake_run()
    real_publish = runner.publish_files

    def publish_then_corrupt(produced_dir, destination, previous):
        produced = real_publish(produced_dir, destination, previous)
        (destination / "synthetic-voting.md").write_text("changed after it was copied")  # e.g. a notebook cell
        return produced

    monkeypatch.setattr(runner, "publish_files", publish_then_corrupt)
    with pytest.raises(ValueError, match="do not match the run.s manifest.*changed since it was hashed"):
        fake_run()
    assert json.loads((destination / "manifest.json").read_text())["status"] == "failed"


def test_clean_exports_removes_only_the_report_directories(root, tmp_path):
    config = (root / "config/reports.toml").read_text()
    reports = config.split("[locations")[0]
    (tmp_path / "config").mkdir()
    (tmp_path / "config/reports.toml").write_text(reports + "\n" + reports.replace("synthetic-voting", "other"))
    for name in ("synthetic-voting", "other", "keep"):
        (tmp_path / "exports" / name).mkdir(parents=True)
        (tmp_path / "exports" / name / "f.txt").write_text(name)
    assert clean_exports(tmp_path, report_id="other") == [tmp_path.resolve() / "exports/other"]
    assert not (tmp_path / "exports/other").exists() and (tmp_path / "exports/synthetic-voting").exists()
    assert clean_exports(tmp_path) == [tmp_path.resolve() / "exports/synthetic-voting"]
    assert (tmp_path / "exports/keep/f.txt").read_text() == "keep"  # not a configured report
    assert clean_exports(tmp_path) == []
    with pytest.raises(ValueError, match="Unknown report"):
        clean_exports(tmp_path, report_id="nope")


def test_the_tracked_notebook_sources_do_not_record_the_kernel():
    """JupyterLab rewrites the kernel's display name on every save; it must stay out of the .py."""
    import tomllib
    repository = Path(__file__).resolve().parents[1]  # this project's own notebooks, not the sample's
    assert tomllib.loads((repository / "jupytext.toml").read_text())["notebook_metadata_filter"] == "-kernelspec"
    for source in (repository / "notebooks").glob("*.py"):
        text = source.read_text()
        if text.startswith("# ---\n"):  # the Jupytext header, when the file has one
            assert "kernelspec" not in text.split("# ---\n")[1].replace("notebook_metadata_filter: -kernelspec", ""), source


def test_missing_inputs_are_all_named_with_what_the_directory_holds(tmp_path):
    from notebook_project.config import expand_inputs
    (tmp_path / "present.csv").write_text("1")
    with pytest.raises(FileNotFoundError, match=r"Required inputs are missing: a\.csv, sub/\*\.csv under .*it holds present\.csv"):
        expand_inputs(tmp_path, ["present.csv", "a.csv", "sub/*.csv"])
    with pytest.raises(FileNotFoundError, match="Required input is missing: x.csv .*the directory does not exist"):
        expand_inputs(tmp_path / "nowhere", ["x.csv"])
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError, match="it is empty"):
        expand_inputs(empty, ["x.csv"])


def test_versions_lists_python_packages_and_tools():
    from notebook_project.cli import versions
    found = versions()
    assert found["python"].count(".") == 2 and found["papermill"] != "not installed" and "pandoc" in found


def test_a_run_is_given_the_publication_the_guide_points_at_and_records_it(fake_run, monkeypatch):
    looked_for = []
    monkeypatch.setattr(runner, "guide_publication", lambda config, root, report_id: looked_for.append(report_id) or "1AbC")
    fake_run()
    assert looked_for == ["synthetic-voting"]
    assert fake_run.state["calls"][-1]["parameters"]["REPRODUCE_PUBLICATION"] == "1AbC"
    assert read_manifest(fake_run.out / "synthetic-voting")["parameters"]["REPRODUCE_PUBLICATION"] == "1AbC"


def test_a_rerun_is_given_its_original_runs_publication_without_looking_for_one(fake_run, monkeypatch):
    def refuse(*args):
        raise AssertionError("a rerun must not look for a publication")

    monkeypatch.setattr(runner, "guide_publication", refuse)
    fake_run(parameters={"REPRODUCE_PUBLICATION": ""})
    assert fake_run.state["calls"][-1]["parameters"]["REPRODUCE_PUBLICATION"] == ""


def test_a_publication_that_cannot_be_found_stops_the_run_before_it_starts(fake_run, monkeypatch):
    from civic_notebook_tools.storage.base import LocationError

    def refuse(*args):
        raise LocationError("drive has no publication or reservation yet")

    monkeypatch.setattr(runner, "guide_publication", refuse)
    with pytest.raises(LocationError, match="no publication or reservation"):
        fake_run()
    assert fake_run.state["calls"] == []
