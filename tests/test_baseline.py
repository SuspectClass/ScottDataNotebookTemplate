import json
from pathlib import Path
import pytest
from notebook_project import baseline
from notebook_project.runner import digest, write_json


def make_run(path: Path, text="Participants: 40\n") -> Path:
    (path / "report").mkdir(parents=True)
    (path / "report/report.md").write_text(text)
    write_json(path / "manifest.json", {"status": "complete", "inputs": {"voters.csv": "input-hash"},
                                        "artifacts": {"report.md": digest(path / "report/report.md")}})
    return path


def test_compare_provenance_and_output_are_separate(tmp_path):
    a = make_run(tmp_path / "a")
    b = make_run(tmp_path / "b")
    data = baseline.manifest(b)
    data["inputs"] = {"voters.csv": "new-input-hash"}
    write_json(b / "manifest.json", data)
    result = baseline.compare(a, b)
    assert result["outputs_equal"] and not result["provenance_equal"]
    (b / "report/report.md").write_text("Participants: 41\n")
    assert not baseline.compare(a, b)["outputs_equal"]
    (b / "report/report.md").unlink()
    assert not baseline.compare(a, b)["outputs_equal"]


def test_explicit_acceptance_and_tamper_detection(tmp_path):
    with pytest.raises(FileNotFoundError, match="No accepted baseline"):
        baseline.accepted(tmp_path)
    run = make_run(tmp_path / ".notebook-baselines/captures/first")
    baseline.accept(tmp_path, "first")
    assert baseline.accepted(tmp_path) == run
    assert json.loads((tmp_path / ".notebook-baselines/.current").read_text())["capture"] == "first"
    (run / "report/report.md").write_text("Tampered")
    with pytest.raises(ValueError, match="artifacts have changed"):
        baseline.accepted(tmp_path)
    with pytest.raises(ValueError, match="modified"):
        baseline.accept(tmp_path, "first")


def test_capture_never_overwrites(tmp_path, monkeypatch):
    run = make_run(tmp_path / "candidate")
    monkeypatch.setattr(baseline, "execute", lambda *args, **kwargs: run)
    captured = baseline.capture(tmp_path, "first")
    original = (captured / "report/report.md").read_bytes()
    with pytest.raises(FileExistsError):
        baseline.capture(tmp_path, "first")
    assert (captured / "report/report.md").read_bytes() == original


def test_repeat_does_not_accept(tmp_path, monkeypatch):
    left = make_run(tmp_path / ".notebook-baselines/captures/first")
    baseline.accept(tmp_path, "first")
    pointer = (tmp_path / ".notebook-baselines/.current").read_bytes()
    right = make_run(tmp_path / "candidate", "Changed result")
    monkeypatch.setattr(baseline, "execute", lambda *args, **kwargs: right)
    _, result = baseline.repeat(tmp_path)
    assert not result["outputs_equal"]
    assert (tmp_path / ".notebook-baselines/.current").read_bytes() == pointer
    assert (left / "report/report.md").read_text() == "Participants: 40\n"


def test_comparator_self_test():
    baseline.self_test()


def test_docx_zip_metadata_is_not_a_content_difference(executed, report, tmp_path):
    import zipfile
    from notebook_project.report_export import export_report
    export_report(executed, tmp_path / "first", report)
    docx = tmp_path / "first" / f"{report.slug}.docx"
    alternate = tmp_path / "repacked.docx"
    with zipfile.ZipFile(docx) as source, zipfile.ZipFile(alternate, "w", compression=zipfile.ZIP_STORED) as dest:
        for name in reversed(source.namelist()):
            data = source.read(name)
            if name == "docProps/core.xml":
                data = data.replace(b"2000-01-01", b"2020-01-01")
            dest.writestr(name, data)
    assert baseline.canonical_docx(docx) == baseline.canonical_docx(alternate)
    with zipfile.ZipFile(alternate, "a") as dest:
        # A style change must still count, even when Markdown is unchanged.
        dest.writestr("word/extra-style.xml", "<style>changed</style>")
    assert baseline.canonical_docx(docx) != baseline.canonical_docx(alternate)


def test_review_escapes_content(tmp_path):
    a = make_run(tmp_path / "a")
    b = make_run(tmp_path / "b", "<script>alert(1)</script>")
    baseline.write_review(a, b, tmp_path / "review")
    assert "<script>" not in (tmp_path / "review/review.html").read_text()
