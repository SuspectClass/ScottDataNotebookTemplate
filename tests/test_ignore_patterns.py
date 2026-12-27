"""This project's publishing code leaves operating-system files out (the list itself is the library's)."""
import json
from pathlib import Path

from civic_notebook_tools.provenance.run_manifest import file_digest
from civic_notebook_tools.provenance.seal import produced_files
from notebook_project.storage.local import LocalStorage
from notebook_project.storage.publication import plan_folder


def make_run(folder: Path) -> None:
    (folder / "sub").mkdir(parents=True)
    (folder / "report.md").write_text("one")
    (folder / "sub" / "t.tsv").write_text("t")
    (folder / "._report.md").write_bytes(b"\x00\x05\x16\x07\x00\x02\x00\x00")  # not text
    (folder / "sub" / "._t.tsv").write_bytes(b"\xb0")
    (folder / ".DS_Store").write_text("junk")


def test_an_older_manifest_that_lists_one_does_not_publish_it(tmp_path):
    make_run(tmp_path)
    listed = {**produced_files(tmp_path), "._report.md": file_digest(tmp_path / "._report.md")}
    (tmp_path / "manifest.json").write_text(json.dumps(
        {"schema_version": 3, "kind": "run", "status": "complete", "git": {"commit": "abc", "clean": True}, "inputs": {}, "unredacted_inputs": [],
         "environment_matches_lock": True, "artifacts": listed}))
    assert [f.path for f in plan_folder(tmp_path).files] == ["report.md", "sub/t.tsv"]


def test_a_publication_folder_does_not_list_them(tmp_path):
    make_run(tmp_path)
    assert [e.path for e in LocalStorage(tmp_path).entries()] == ["report.md", "sub/t.tsv"]
