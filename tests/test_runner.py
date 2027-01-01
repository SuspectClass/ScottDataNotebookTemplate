import pytest
from pathlib import Path
from notebook_project.config import load_report, relative_path
from notebook_project.snapshot_adapter import SnapshotAdapter
from civic_notebook_tools.notebooks.working_copies import materialize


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
    from civic_notebook_tools.devtools.versions import versions
    found = versions()
    assert found["python"].count(".") == 2 and found["papermill"] != "not installed" and "pandoc" in found
