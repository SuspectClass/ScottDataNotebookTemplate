"""Comparing two sealed exports folders with the snapshot comparison engine."""

import re
import json
import zipfile
from pathlib import Path

import pytest

from flock.compare import CompareError, compare_exports, compare_provenance, latest_run_exports, main, report
from flock.run_manifest import write_manifest
from flock.template_snapshot.snapshot_adapter import SnapshotAdapter
from tests.test_seal import CONFIG

CORE_XML = '<cp:coreProperties xmlns:dcterms="http://purl.org/dc/terms/" xmlns:cp="x"><dcterms:created>{}</dcterms:created></cp:coreProperties>'


def manifest(**changes):
    base = {"kind": "run", "status": "complete", "run_id": "r1", "parameters": {"INCLUDE_COMMENTARY": True},
            "git": {"commit": "a" * 40, "clean": True}, "lock_sha256": "L" * 64, "python": "3.14.7 (main)",
            "pandoc": "pandoc 3.1", "inputs": {"a.csv": "1", "b.csv": "2"},
            "artifacts": {}, "report_id": "demo", "report_config": "config/reports.toml", "schema_version": 3}
    return {**base, **changes}


def make_folder(root: Path, files: dict[str, str | bytes] | None = None, **changes) -> Path:
    root.mkdir(parents=True)
    for name, data in (files or {"report.md": "hello", "tables/a.tsv": "a\tb\n1\t2\n"}).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data if isinstance(data, bytes) else data.encode())
    write_manifest(root, manifest(**changes))
    return root


def docx(created: str, body: str = "same") -> bytes:
    import io
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", body)
        archive.writestr("docProps/core.xml", CORE_XML.format(created))
    return buffer.getvalue()


def test_identical_folders_are_identical_and_pulled_extras_are_ignored(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", run_id="r2")  # a different run id and time are not a difference
    (one / "publication.json").write_text("{}")  # what `poe publications pull` adds
    comparison = compare_exports(one, two, adapter=adapter)
    assert comparison.identical and comparison.differences == []
    assert comparison.compared == 3  # report.md, tables/a.tsv, manifest.json


def test_a_changed_file_is_named(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", {"report.md": "hello, changed", "tables/a.tsv": "a\tb\n1\t2\n"})
    comparison = compare_exports(one, two, adapter=adapter)
    assert not comparison.identical
    assert any(d.startswith("exports/report.md") or "report.md" in d for d in comparison.differences)
    assert "tables/a.tsv" not in " ".join(comparison.differences)


def test_a_file_missing_from_one_side_is_a_difference(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", {"report.md": "hello"})
    comparison = compare_exports(one, two, adapter=adapter)
    assert any("a.tsv" in d for d in comparison.differences)


def test_word_files_that_differ_only_in_their_creation_time_are_equivalent(tmp_path, adapter):
    one = make_folder(tmp_path / "one", {"report.docx": docx("2026-11-30T10:00:00Z")})
    two = make_folder(tmp_path / "two", {"report.docx": docx("2026-11-30T11:30:00Z")})
    comparison = compare_exports(one, two, adapter=adapter)
    assert comparison.identical and comparison.equivalent == ["exports/report.docx"]
    three = make_folder(tmp_path / "three", {"report.docx": docx("2026-11-30T11:30:00Z", body="different text")})
    assert not compare_exports(one, three, adapter=adapter).identical


def test_what_the_runs_were_made_from_is_reported_without_deciding_the_files(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", git={"commit": "b" * 40, "clean": True}, pandoc="pandoc 3.2",
                      inputs={"a.csv": "1", "b.csv": "changed", "c.csv": "3"})
    comparison = compare_exports(one, two, adapter=adapter)
    assert comparison.identical  # the files are the same even though the provenance is not
    rows = {row.name: row for row in comparison.provenance}
    assert not rows["code commit"].same and rows["code commit"].baseline == "aaaaaaaa"
    assert not rows["pandoc"].same and rows["lockfile"].same and rows["settings"].same
    assert rows["inputs"].detail == ["changed: b.csv", "only in candidate: c.csv"]
    text = report(comparison, review=None)
    assert "DIFFERENT  code commit: aaaaaaaa vs bbbbbbbb" in text and text.rstrip().endswith("Result:               identical")


def test_a_long_list_says_how_many_more_there_are(tmp_path, adapter):
    one = make_folder(tmp_path / "one", inputs={f"f{i}.csv": "1" for i in range(12)})
    two = make_folder(tmp_path / "two", inputs={})
    text = report(compare_exports(one, two, adapter=adapter), review=None)
    assert "(+4 more)" in text


def test_a_different_setting_is_reported(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", parameters={"INCLUDE_COMMENTARY": False})
    rows = {row.name: row for row in compare_exports(one, two, adapter=adapter).provenance}
    assert not rows["settings"].same


def test_the_provenance_of_two_equal_manifests_is_all_the_same():
    assert all(row.same for row in compare_provenance(manifest(), manifest(run_id="r2")))


def test_a_folder_that_is_not_sealed_is_refused(tmp_path, adapter):
    sealed = make_folder(tmp_path / "sealed")
    (tmp_path / "plain").mkdir()
    with pytest.raises(CompareError, match="Not a sealed exports folder"):
        compare_exports(sealed, tmp_path / "plain", adapter=adapter)
    with pytest.raises(CompareError, match="Not a sealed exports folder"):
        compare_exports(tmp_path / "missing", sealed, adapter=adapter)


def test_the_newest_run_is_the_default_candidate(tmp_path):
    runs = tmp_path / "runs"
    for name in ("20261130T090000Z-aaaa", "20261130T120000Z-bbbb", "20261129T230000Z-cccc"):
        make_folder(runs / name / "exports")
    (runs / "20261201T000000Z-dddd").mkdir()  # a run that failed has no sealed exports
    assert latest_run_exports(runs) == runs / "20261130T120000Z-bbbb" / "exports"
    with pytest.raises(CompareError, match="No run with a sealed exports folder"):
        latest_run_exports(tmp_path / "none")


def test_the_command_exits_zero_when_identical_and_one_when_not(tmp_path, capsys, monkeypatch):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", run_id="r2")
    other = make_folder(tmp_path / "other", {"report.md": "changed", "tables/a.tsv": "a\tb\n1\t2\n"})
    monkeypatch.setattr("flock.compare.SnapshotAdapter", lambda *a, **k: _demo_adapter(tmp_path))
    monkeypatch.setattr("flock.compare.mode_label", lambda adapter, commentary: "demo/commentary-on")
    assert main([str(one), str(two)]) == 0
    assert capsys.readouterr().out.rstrip().endswith("Result:               identical")
    assert main([str(one), str(other), "--review", str(tmp_path / "review.html")]) == 1
    assert re.search(r"Result: +1 different\s*$", capsys.readouterr().out)
    assert (tmp_path / "review.html").is_file()
    assert main([str(one), str(tmp_path / "nothing")]) == 2
    assert "Not a sealed exports folder" in capsys.readouterr().err


def _demo_adapter(tmp_path):
    root = tmp_path / "code-for-main"
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "reports.toml").write_text(CONFIG)
    return SnapshotAdapter(root, "config/reports.toml", "demo")


def test_the_manifest_is_valid_json_after_wrapping(tmp_path, adapter):
    # The wrapped copy is temporary: nothing is left behind next to the folders.
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two")
    compare_exports(one, two, adapter=adapter)
    assert sorted(p.name for p in one.iterdir()) == ["manifest.json", "report.md", "tables"]
    json.loads((one / "manifest.json").read_text())
