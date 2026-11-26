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
