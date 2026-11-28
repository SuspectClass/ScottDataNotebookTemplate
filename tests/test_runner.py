import pytest
from notebook_project.config import load_report, relative_path
from notebook_project.runner import execute, materialize


def test_materialize_preserves_tags_and_refuses_overwrite(root, tmp_path):
    import nbformat
    destination = tmp_path / "local.ipynb"
    materialize(root / "notebooks/example_report.py", destination)
    notebook = nbformat.read(destination, as_version=4)
    tags = [tag for cell in notebook.cells for tag in cell.metadata.get("tags", [])]
    assert "parameters" in tags and "markdown-template:overview" in tags
    assert all(not c.get("outputs") for c in notebook.cells)
    with pytest.raises(FileExistsError):
        materialize(root / "notebooks/example_report.py", destination)


def test_missing_inputs_fail_before_creating_run(root, tmp_path):
    with pytest.raises(FileNotFoundError, match="Required input"):
        execute(root, input_root=tmp_path, output_root=tmp_path / "outputs")
    assert not (tmp_path / "outputs").exists()


def test_output_cannot_overlap_inputs(root, inputs):
    with pytest.raises(ValueError, match="outside"):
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


def test_inputs_are_read_in_place_and_a_change_during_execution_fails(root, inputs, tmp_path, monkeypatch):
    from notebook_project import runner
    seen = {}

    def run_notebook(source, destination, *, parameters, **kwargs):
        seen["input_root"] = parameters["INPUT_ROOT"]
        (inputs / "voters.csv").write_text("changed")

    monkeypatch.setattr(runner.papermill, "execute_notebook", run_notebook)
    monkeypatch.setattr(runner, "export_report", lambda *args, **kwargs: None)
    with pytest.raises(RuntimeError, match="Input changed during execution"):
        execute(root, input_root=inputs, output_root=tmp_path / "out")
    assert seen["input_root"] == str(inputs.resolve())
    (failed,) = (tmp_path / "out").iterdir()
    assert not (failed / "snapshot" / "inputs").exists()
    assert (failed / "failure.json").is_file()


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
