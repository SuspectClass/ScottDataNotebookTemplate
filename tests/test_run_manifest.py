"""Reading and writing the manifest: a missing manifest is normal, a damaged one is an error."""

import json
import os

import pytest

from notebook_project.run_manifest import COMPLETE, MANIFEST_FILE, mark_mixed, read_manifest, write_manifest


def test_a_folder_without_a_manifest_makes_no_claim(tmp_path):
    assert read_manifest(tmp_path) is None


def test_a_manifest_round_trips(tmp_path):
    write_manifest(tmp_path, {"status": COMPLETE, "artifacts": {"a": "1"}})
    assert read_manifest(tmp_path) == {"status": COMPLETE, "artifacts": {"a": "1"}}
    assert (tmp_path / MANIFEST_FILE).read_text().endswith("}\n")


def test_a_manifest_that_is_not_json_is_an_error_not_an_absent_manifest(tmp_path):
    (tmp_path / MANIFEST_FILE).write_text('{"status": "comp')  # cut off mid-write
    with pytest.raises(ValueError, match="not valid JSON"):
        read_manifest(tmp_path)


def test_a_manifest_that_is_not_an_object_is_an_error(tmp_path):
    (tmp_path / MANIFEST_FILE).write_text("[1, 2]")
    with pytest.raises(ValueError, match="expected a JSON object"):
        read_manifest(tmp_path)


def test_marking_a_damaged_manifest_mixed_fails_instead_of_doing_nothing(tmp_path):
    (tmp_path / MANIFEST_FILE).write_text("not json")
    with pytest.raises(ValueError):
        mark_mixed(tmp_path, "extra file")


def test_writing_leaves_no_temporary_file(tmp_path):
    write_manifest(tmp_path, {"status": COMPLETE})
    assert [path.name for path in tmp_path.iterdir()] == [MANIFEST_FILE]


def test_a_failed_write_keeps_the_earlier_manifest_whole(tmp_path, monkeypatch):
    write_manifest(tmp_path, {"status": COMPLETE})

    def fail(source, destination):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        write_manifest(tmp_path, {"status": "changed"})
    monkeypatch.undo()
    assert json.loads((tmp_path / MANIFEST_FILE).read_text()) == {"status": COMPLETE}
    assert [path.name for path in tmp_path.iterdir()] == [MANIFEST_FILE]  # the temporary file is removed
