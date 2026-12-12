"""The notebook says which input files it read; the manifest takes that from it."""
import json
import pytest
from notebook_project.input_files import InputFiles
from notebook_project.run_manifest import COMPLETE, file_digest


@pytest.fixture
def folders(tmp_path):
    inputs, out = tmp_path / "inputs", tmp_path / "out"
    (inputs / "sub").mkdir(parents=True)
    (inputs / "a.csv").write_text("a")
    (inputs / "sub" / "b.csv").write_text("b")
    (inputs / "sub" / "c.csv").write_text("c")
    return inputs, out


def _recorded(out):
    return json.loads((out / "manifest.json").read_text())


def test_files_read_through_it_are_recorded_with_their_hashes_in_a_partial_manifest(folders):
    inputs, out = folders
    reader = InputFiles(inputs, out)
    assert reader.file("a.csv") == inputs / "a.csv"
    assert reader.files("sub/*.csv") == [inputs / "sub" / "b.csv", inputs / "sub" / "c.csv"]
    assert _recorded(out) == {"status": "unsealed", "inputs": {
        "a.csv": file_digest(inputs / "a.csv"), "sub/b.csv": file_digest(inputs / "sub" / "b.csv"),
        "sub/c.csv": file_digest(inputs / "sub" / "c.csv")}}


def test_an_interactive_session_writes_nothing(folders):
    inputs, out = folders
    assert InputFiles(inputs).file("a.csv") == inputs / "a.csv"
    assert not out.exists()


def test_a_missing_input_is_named_and_nothing_is_recorded(folders):
    inputs, out = folders
    with pytest.raises(FileNotFoundError, match=r"Required input is missing: nope\.csv"):
        InputFiles(inputs, out).file("nope.csv")
    assert not out.exists()


def test_file_wants_exactly_one_match(folders):
    inputs, out = folders
    with pytest.raises(ValueError, match="matches 2 files"):
        InputFiles(inputs, out).file("sub/*.csv")


def test_a_sealed_manifest_is_not_written_over(folders):
    inputs, out = folders
    out.mkdir()
    (out / "manifest.json").write_text(json.dumps({"status": COMPLETE}))
    with pytest.raises(ValueError, match="already holds a sealed manifest"):
        InputFiles(inputs, out).file("a.csv")
