import json

import pytest
from pathlib import Path
from notebook_project.config import load_report, relative_path
from notebook_project import runner
from notebook_project.runner import clean_exports, execute, materialize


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


def test_missing_inputs_fail_before_creating_run(root, tmp_path):
    with pytest.raises(FileNotFoundError, match="Required input"):
        execute(root, input_root=tmp_path, output_root=tmp_path / "outputs")
    assert not (tmp_path / "outputs").exists()


def test_output_cannot_overlap_inputs(root, inputs):
    with pytest.raises(ValueError, match="must not contain each other"):
        execute(root, input_root=inputs, output_root=inputs / "exports")


def test_unknown_parameter_is_an_error(root):
    with pytest.raises(ValueError, match="declared"):
        execute(root, parameters={"TYPO": 42})


@pytest.mark.parametrize("path", ["../escape", "/absolute", "a/../b", "a\\b"])
def test_unsafe_config_paths(path):
    with pytest.raises(ValueError):
        relative_path(path)


def test_duplicate_report_destinations(root, tmp_path):
    config = tmp_path / "reports.toml"
    original = (root / "config/reports.toml").read_text().split("[snapshot]")[0]
    config.write_text(original + "\n" + original.replace('id = "synthetic-voting"', 'id = "other"'))
    with pytest.raises(ValueError, match="Duplicate"):
        load_report(root, str(config))


def test_kernel_rejects_external_network():
    from notebook_project.kernel import local_address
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
def fake_run(root, inputs, tmp_path, monkeypatch):
    """Run the report with a fake kernel: ``produce(files)`` sets what the exporter writes."""
    state = {"files": {"synthetic-voting.md": "report"}, "fail": None, "calls": []}

    def run_notebook(source, destination, *, parameters, **kwargs):
        state["calls"].append({"cwd": kwargs.get("cwd"), "parameters": parameters, "progress": kwargs.get("progress_bar")})
        Path(destination).write_text("{}")
        if state["fail"]:
            raise RuntimeError(state["fail"])

    def export(executed, destination, report):
        for name, text in state["files"].items():
            target = Path(destination) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)

    monkeypatch.setattr(runner.papermill, "execute_notebook", run_notebook)
    monkeypatch.setattr(runner, "export_report", export)
    out = tmp_path / "out"

    def run(**kwargs):
        return execute(root, input_root=inputs, output_root=out, skip_git=True, **kwargs)

    run.state, run.out = state, out
    return run


def test_a_run_writes_its_outputs_in_place_with_a_complete_manifest(fake_run, inputs):
    fake_run.state["files"] = {"synthetic-voting.md": "report", "tables/t.tsv": "a\tb\n", "media/p.png": "png"}
    destination = fake_run()
    assert destination == fake_run.out.resolve() / "synthetic-voting"
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "complete" and sorted(manifest["artifacts"]) == ["media/p.png", "synthetic-voting.md", "tables/t.tsv"]
    assert manifest["git"]["note"] == "skipped (--no-git)"
    assert set(manifest["inputs"]) >= {"voters.csv", "participation.csv"}
    assert not {"source", "notebooks"} & set(manifest)  # no code hashes, no notebook copies
    assert sorted(p.name for p in destination.iterdir()) == ["manifest.json", "media", "synthetic-voting.md", "tables"]
    assert fake_run.state["calls"][0]["cwd"] == str(runner.Path(__file__).resolve().parents[1])
    assert fake_run.state["calls"][0]["parameters"]["OUTPUT_ROOT"] != str(destination)  # scratch, not the real directory
    assert fake_run.state["calls"][0]["parameters"]["AUTOMATED_RUN"] is True
    assert manifest["environment_matches_lock"] is True and "packages" not in manifest


def test_the_manifest_records_the_settings_the_run_used(fake_run):
    destination = fake_run(parameters={"FOCUS_ELECTION": "2024-11-05"})
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["parameters"]["FOCUS_ELECTION"] == "2024-11-05"  # the declared defaults with the override applied
    assert set(manifest["parameters"]) >= {"ELECTIONS", "FOCUS_ELECTION"}
    injected = manifest["execution_parameters"]  # everything the notebook was given, reserved names included
    assert injected["FOCUS_ELECTION"] == "2024-11-05" and injected["AUTOMATED_RUN"] is True
    assert injected["REPORT_ID"] == "synthetic-voting"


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
    from notebook_project.figures import FigureManager
    destination = fake_run()
    figure, axis = plt.subplots()
    axis.set_title("Figure 1. A title")
    FigureManager({"plot": "alt"}, export_dir=destination).render(figure, "plot")
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "mixed" and "plot.png" in manifest["mixed_reason"]


def test_runs_warn_when_the_tree_is_not_clean_or_has_no_git(root, inputs, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner.papermill, "execute_notebook", lambda *a, **k: None)
    monkeypatch.setattr(runner, "export_report", lambda e, d, r: Path(d).mkdir(parents=True, exist_ok=True))
    state = {"commit": "a" * 40, "clean": False, "changed_files": ["src/x.py"]}
    monkeypatch.setattr(runner, "read_git_state", lambda root, skip=False: state)
    execute(root, input_root=inputs, output_root=tmp_path / "out")
    assert "unclean working tree (1 changed file(s): src/x.py)" in capsys.readouterr().err
    state.update(commit=None, clean=None, note="not a Git repository", changed_files=[])
    execute(root, input_root=inputs, output_root=tmp_path / "out")
    assert "no Git revision recorded (not a Git repository)" in capsys.readouterr().err


def test_clean_exports_removes_only_the_report_directories(root, tmp_path):
    config = (root / "config/reports.toml").read_text()
    reports = config.split("[snapshot]")[0]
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


def test_the_tracked_notebook_source_does_not_record_the_kernel(root):
    """JupyterLab rewrites the kernel's display name on every save; it must stay out of the .py."""
    import tomllib
    assert tomllib.loads((root / "jupytext.toml").read_text())["notebook_metadata_filter"] == "-kernelspec"
    header = (root / "notebooks/example_report.py").read_text().split("# ---\n")[1]
    assert "kernelspec" not in header.replace("notebook_metadata_filter: -kernelspec", "")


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
