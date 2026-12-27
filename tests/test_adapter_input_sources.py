"""A report that names an `input_sources` table: checked before the seal, recorded in the sealed manifest."""
from dataclasses import replace

import pytest

from notebook_project.input_sources import COLUMNS
from notebook_project.run_manifest import file_digest, read_manifest, write_manifest


@pytest.fixture
def run(adapter, tmp_path, monkeypatch):
    """The adapter's report reading one file, with seal_exports standing in for the seal."""
    report, parameters = next(iter(adapter.members.values()))
    label = next(iter(adapter.members))
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    (data / "a.csv").write_text("a\n")
    adapter.configure_input_dir(data)
    exports = tmp_path / "exports-under-test"
    exports.mkdir()
    write_manifest(exports, {"status": "unsealed", "inputs": {"a.csv": file_digest(data / "a.csv")}})
    monkeypatch.setattr("notebook_project.snapshot_adapter.seal_exports",
                        lambda adapter, label, folder: read_manifest(folder) or {})

    def seal(table="input_sources.csv"):
        adapter.members[label] = (replace(report, input_sources=table), parameters)
        adapter.finalize_exports(label, exports)
        return read_manifest(exports)

    row = {column: "" for column in COLUMNS} | {"source_file": "a.csv", "capture_basis": "by hand",
                                                "sha256": file_digest(data / "a.csv")}
    (data / "input_sources.csv").write_text(",".join(COLUMNS) + "\n" + ",".join(row[c] for c in COLUMNS) + "\n")
    return seal, data


def test_the_table_is_listed_as_an_input_and_each_origin_recorded(run):
    seal, data = run
    manifest = seal()
    assert manifest["inputs"]["input_sources.csv"] == file_digest(data / "input_sources.csv")
    assert list(manifest["input_sources"]) == ["a.csv"] and manifest["input_sources"]["a.csv"]["type"] == "stored"


def test_a_report_with_no_table_records_nothing(run):
    seal, _ = run
    manifest = seal(table=None)
    assert "input_sources" not in manifest and list(manifest["inputs"]) == ["a.csv"]


def test_an_input_that_changed_stops_the_seal(run):
    seal, data = run
    (data / "input_sources.csv").write_text(",".join(COLUMNS) + "\n")
    with pytest.raises(ValueError, match="has no row for a.csv"):
        seal()
