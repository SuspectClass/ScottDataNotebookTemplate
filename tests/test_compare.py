"""Comparing two sealed exports folders with the snapshot comparison engine."""

import re
import json
import zipfile
from pathlib import Path

import pytest

from notebook_project.compare import CompareError, compare_exports, compare_provenance, main, report, report_exports
from civic_notebook_tools.provenance.run_manifest import write_manifest

CORE_XML = '<cp:coreProperties xmlns:dcterms="http://purl.org/dc/terms/" xmlns:cp="x"><dcterms:created>{}</dcterms:created></cp:coreProperties>'


def manifest(**changes):
    base = {"kind": "run", "status": "complete", "run_id": "r1", "parameters": {"VALUE": 1},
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
    comparison = compare_exports(one, two, project_root=adapter.root, adapter=adapter)
    assert comparison.identical and comparison.differences == []
    assert comparison.compared == 3  # report.md, tables/a.tsv, manifest.json


def test_a_changed_file_is_named(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", {"report.md": "hello, changed", "tables/a.tsv": "a\tb\n1\t2\n"})
    comparison = compare_exports(one, two, project_root=adapter.root, adapter=adapter)
    assert not comparison.identical
    assert any(d.startswith("exports/report.md") or "report.md" in d for d in comparison.differences)
    assert "tables/a.tsv" not in " ".join(comparison.differences)


def test_a_file_missing_from_one_side_is_a_difference(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", {"report.md": "hello"})
    comparison = compare_exports(one, two, project_root=adapter.root, adapter=adapter)
    assert any("a.tsv" in d for d in comparison.differences)


def test_word_files_that_differ_only_in_their_creation_time_are_equivalent(tmp_path, adapter):
    one = make_folder(tmp_path / "one", {"report.docx": docx("2026-11-30T10:00:00Z")})
    two = make_folder(tmp_path / "two", {"report.docx": docx("2026-11-30T11:30:00Z")})
    comparison = compare_exports(one, two, project_root=adapter.root, adapter=adapter)
    assert comparison.identical and comparison.equivalent == ["exports/report.docx"]
    three = make_folder(tmp_path / "three", {"report.docx": docx("2026-11-30T11:30:00Z", body="different text")})
    assert not compare_exports(one, three, project_root=adapter.root, adapter=adapter).identical


def test_what_the_runs_were_made_from_is_reported_without_deciding_the_files(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", git={"commit": "b" * 40, "clean": True}, pandoc="pandoc 3.2",
                      inputs={"a.csv": "1", "b.csv": "changed", "c.csv": "3"})
    comparison = compare_exports(one, two, project_root=adapter.root, adapter=adapter)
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
    text = report(compare_exports(one, two, project_root=adapter.root, adapter=adapter), review=None)
    assert "(+4 more)" in text


def test_a_different_setting_is_reported(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", parameters={"VALUE": 2})
    rows = {row.name: row for row in compare_exports(one, two, project_root=adapter.root, adapter=adapter).provenance}
    assert not rows["settings"].same


def test_the_provenance_of_two_equal_manifests_is_all_the_same():
    assert all(row.same for row in compare_provenance(manifest(), manifest(run_id="r2")))


def test_runs_of_two_different_reports_are_refused(tmp_path, adapter):
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", report_id="other")
    with pytest.raises(CompareError, match="These are different reports: .*one is demo, .*two is other"):
        compare_exports(one, two, project_root=adapter.root, adapter=adapter)


def test_a_folder_that_is_not_sealed_is_refused(tmp_path, adapter):
    sealed = make_folder(tmp_path / "sealed")
    (tmp_path / "plain").mkdir()
    with pytest.raises(CompareError, match="Not a sealed exports folder"):
        compare_exports(sealed, tmp_path / "plain", project_root=adapter.root, adapter=adapter)
    with pytest.raises(CompareError, match="Not a sealed exports folder"):
        compare_exports(tmp_path / "missing", sealed, project_root=adapter.root, adapter=adapter)


def test_the_default_candidate_is_the_reports_own_exports(tmp_path, adapter):
    root = adapter.root
    baseline = make_folder(tmp_path / "pulled")
    with pytest.raises(CompareError, match="Nothing sealed to compare with"):
        report_exports(root, baseline)
    own = make_folder(root / "exports" / "demo", run_id="r2")
    assert report_exports(root, baseline) == own.resolve()


def test_the_command_exits_zero_when_identical_and_one_when_not(tmp_path, capsys, adapter):
    root = str(adapter.root)
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two", run_id="r2")
    other = make_folder(tmp_path / "other", {"report.md": "changed", "tables/a.tsv": "a\tb\n1\t2\n"})
    assert main(["--project-root", root, str(one), str(two)]) == 0
    assert capsys.readouterr().out.rstrip().endswith("Result:               identical")
    assert main(["--project-root", root, str(one), str(other), "--review", str(tmp_path / "review.html")]) == 1
    assert re.search(r"Result: +1 different\s*$", capsys.readouterr().out)
    assert (tmp_path / "review.html").is_file()
    assert main(["--project-root", root, str(one), str(tmp_path / "nothing")]) == 2
    assert "Not a sealed exports folder" in capsys.readouterr().err


def test_the_command_compares_runs_made_without_git(tmp_path, adapter, capsys):
    unknown = {"commit": None, "clean": None, "changed_files": []}
    one, two = make_folder(tmp_path / "one", git=unknown), make_folder(tmp_path / "two", git=unknown)
    assert main(["--project-root", str(adapter.root), str(one), str(two)]) == 0
    assert "commit unknown" in capsys.readouterr().out


def test_the_manifest_is_valid_json_after_wrapping(tmp_path, adapter):
    # The wrapped copy is temporary: nothing is left behind next to the folders.
    one = make_folder(tmp_path / "one")
    two = make_folder(tmp_path / "two")
    compare_exports(one, two, project_root=adapter.root, adapter=adapter)
    assert sorted(p.name for p in one.iterdir()) == ["manifest.json", "report.md", "tables"]
    json.loads((one / "manifest.json").read_text())


def test_runs_made_without_git_are_compared_and_their_commit_is_not_called_the_same():
    unknown = {"commit": None, "clean": None, "changed_files": []}
    for a, b in ((manifest(git=unknown), manifest(git=unknown)), (manifest(), manifest(git=unknown))):
        rows = {row.name: row for row in compare_provenance(a, b)}
        assert not rows["code commit"].same and not rows["clean tree"].same
        assert "unknown" in str(rows["code commit"])
