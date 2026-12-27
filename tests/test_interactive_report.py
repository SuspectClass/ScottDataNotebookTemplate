import json
from pathlib import Path
import nbformat
import pytest
from IPython.core.interactiveshell import InteractiveShell

from notebook_project.config import TemplateReport
from notebook_project.interactive_report import InteractiveReport
from civic_notebook_tools.provenance.run_manifest import INTERACTIVE, SCHEMA_VERSION

REPORT = TemplateReport(id="demo", source="demo.py", slug="demo", title="Demo", input_root="data",
                required_templates=["intro"])
SETUP = "from civic_notebook_tools.authoring.report_display import markdown"
INTRO = 'markdown("Hello **world**", "intro")'


@pytest.fixture
def shell():
    shell = InteractiveShell.instance()
    yield shell
    previous = getattr(shell, "_notebook_project_report_capture", None)
    if previous is not None:
        previous.close()


def write_notebook(path, cells):
    template = nbformat.v4.new_markdown_cell("The template source", metadata={"tags": ["markdown-template:intro", "report_internal"]})
    nbformat.write(nbformat.v4.new_notebook(cells=[template] + [
        nbformat.v4.new_code_cell(source, id=cell_id) if cell_id is not None else nbformat.v4.new_code_cell(source)
        for cell_id, source in cells]), path)


@pytest.fixture
def session(shell, tmp_path):
    path = tmp_path / "demo.ipynb"
    write_notebook(path, [("setup", SETUP), ("intro", INTRO)])
    return InteractiveReport(path, shell=shell), path


def run(shell, source, cell_id):
    result = shell.run_cell(source, cell_id=cell_id)
    return result


def test_the_session_exports_what_ran_and_previews_the_markdown(session, shell, tmp_path, monkeypatch):
    report_session, _ = session
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    shown = []
    monkeypatch.setattr("IPython.display.display", lambda obj: shown.append(obj))
    destination = report_session.export(REPORT, project_root=tmp_path)
    assert destination == tmp_path.resolve() / "exports" / "demo"
    assert "Hello **world**" in (destination / "demo.md").read_text() and (destination / "demo.docx").is_file()
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "mixed" and (manifest["kind"], manifest["schema_version"]) == (INTERACTIVE, SCHEMA_VERSION)
    assert "interactive session" in manifest["mixed_reason"] and manifest["missing"] == []
    assert sorted(manifest["artifacts"]) == ["demo.docx", "demo.md"]
    assert len(shown) == 1 and "Hello **world**" in shown[0].data


def test_write_puts_only_the_report_files_in_the_folder_it_is_given(session, shell, tmp_path):
    report_session, _ = session
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    destination = tmp_path / "out"
    assert report_session.write(REPORT, destination) == []
    assert sorted(path.name for path in destination.iterdir()) == ["demo.docx", "demo.md"]  # no manifest: the runner seals


def test_write_may_be_run_again_and_marks_a_complete_run_mixed(session, shell, tmp_path):
    report_session, _ = session
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    destination = tmp_path / "out"
    destination.mkdir()
    (destination / "manifest.json").write_text(json.dumps({"status": "complete", "artifacts": {}}))
    (destination / "other.txt").write_text("not the report's")
    report_session.write(REPORT, destination)
    report_session.write(REPORT, destination)  # the same cell run again
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "mixed" and "rewritten" in manifest["mixed_reason"]
    assert (destination / "other.txt").exists() and (destination / "demo.md").is_file()


def test_write_refuses_a_report_with_a_cell_that_has_not_run(session, shell, tmp_path):
    report_session, _ = session
    run(shell, SETUP, "setup")
    with pytest.raises(ValueError, match="Cells not run"):
        report_session.write(REPORT, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cells_that_ran_before_the_session_started_are_not_reported_as_unrun(shell, tmp_path):
    path = tmp_path / "demo.ipynb"
    creator = "session = InteractiveReport(notebook_path)"
    write_notebook(path, [("params", "x = 1"), ("setup", SETUP), ("creator", creator), ("intro", INTRO)])
    shell.user_ns.update(InteractiveReport=InteractiveReport, notebook_path=path)
    run(shell, "x = 1", "params")
    run(shell, SETUP, "setup")
    run(shell, creator, "creator")  # the session starts here, so the three cells above cannot be recorded
    session = shell.user_ns["session"]
    assert session.created_in == creator
    run(shell, INTRO, "intro")
    destination = session.export(REPORT, project_root=tmp_path, preview=False)  # not partial, and no complaint
    assert "Hello **world**" in (destination / "demo.md").read_text()
    # A cell below the creator that was skipped is still caught.
    write_notebook(path, [("params", "x = 1"), ("creator", creator), ("intro", INTRO), ("later", "y = 2")])
    with pytest.raises(ValueError, match="Cells not run in this session: 'y = 2'"):
        session.export(REPORT, project_root=tmp_path, preview=False)


def test_every_export_says_what_it_read_and_warns_when_the_saved_file_is_older_than_the_last_run(
        session, shell, tmp_path, capsys):
    import os
    import time
    report_session, path = session
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    now = time.time()
    os.utime(path, (now + 60, now + 60))  # saved after the last run
    capsys.readouterr()
    destination = report_session.export(REPORT, project_root=tmp_path, preview=False)
    err = capsys.readouterr().err
    assert "Read demo.ipynb, last saved" in err and "last cell ran" in err and "older than your last cell run" not in err
    assert json.loads((destination / "manifest.json").read_text())["notebook"]["older_than_last_run"] is False
    os.utime(path, (now - 600, now - 600))  # saved long before the last run: later edits would be invisible
    destination = report_session.export(REPORT, project_root=tmp_path, preview=False)
    err = capsys.readouterr().err
    assert "WARNING: the saved notebook is older than your last cell run" in err
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["notebook"]["older_than_last_run"] is True and manifest["notebook"]["file"] == "demo.ipynb"


def test_a_rerun_replaces_the_earlier_display(session, shell, tmp_path):
    report_session, path = session
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    run(shell, INTRO, "intro")  # a second run must not duplicate the output
    destination = report_session.export(REPORT, project_root=tmp_path, preview=False)
    assert (destination / "demo.md").read_text().count("Hello **world**") == 1


def test_an_unrun_cell_blocks_the_export_unless_partial(session, shell, tmp_path):
    report_session, _ = session
    run(shell, SETUP, "setup")  # the intro cell has not run
    with pytest.raises(ValueError, match="Cells not run in this session: 'markdown"):
        report_session.export(REPORT, project_root=tmp_path, preview=False)
    destination = report_session.export(REPORT, project_root=tmp_path, allow_partial=True, preview=False)
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "mixed" and "partial" in manifest["mixed_reason"]
    assert any("intro" in item for item in manifest["missing"])
    assert (destination / "demo.md").read_text().startswith("> **Partial preview, not a finished report.**")


def test_a_failed_cell_blocks_even_a_partial_export(session, shell, tmp_path):
    report_session, path = session
    run(shell, SETUP, "setup")
    write_notebook(path, [("setup", SETUP), ("intro", "1/0")])
    assert run(shell, "1/0", "intro").error_in_exec is not None
    with pytest.raises(ValueError, match="Cells with errors in this session"):
        report_session.export(REPORT, project_root=tmp_path, allow_partial=True, preview=False)
    run(shell, INTRO, "intro")  # fixing and rerunning clears it
    write_notebook(path, [("setup", SETUP), ("intro", INTRO)])
    assert report_session.export(REPORT, project_root=tmp_path, preview=False).is_dir()


def test_a_cell_edited_after_it_ran_is_rejected(session, shell, tmp_path):
    report_session, path = session
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    write_notebook(path, [("setup", SETUP), ("intro", 'markdown("Hello, edited", "intro")')])
    with pytest.raises(ValueError, match="differs from what ran: it was edited and saved after it ran"):
        report_session.export(REPORT, project_root=tmp_path, preview=False)


def test_identical_cells_are_told_apart_by_id_but_not_without_one(shell, tmp_path):
    path = tmp_path / "twins.ipynb"
    write_notebook(path, [("a", 'markdown("one", "intro")'), ("b", 'markdown("one", "intro")')])
    with_ids = InteractiveReport(path, shell=shell)
    run(shell, 'markdown("one", "intro")', "a")
    run(shell, 'markdown("one", "intro")', "b")
    notebook = with_ids.notebook()  # the kernel's ids match the file's: no ambiguity
    assert [len(c.outputs) for c in notebook.cells if c.cell_type == "code"] == [1, 1]
    without_ids = InteractiveReport(path, shell=shell)
    run(shell, 'markdown("one", "intro")', None)  # a kernel that reports no cell id
    with pytest.raises(ValueError, match="identical source and no cell id"):
        without_ids.notebook()


def test_starting_a_new_session_closes_the_old_one_and_close_restores_publishing(shell, tmp_path):
    path = tmp_path / "demo.ipynb"
    write_notebook(path, [("setup", SETUP)])
    original = shell.display_pub.publish
    first = InteractiveReport(path, shell=shell)
    second = InteractiveReport(path, shell=shell)
    assert shell.display_pub.publish != original and first is not second
    run(shell, SETUP, "setup")
    assert not first.runs and "setup" in second.runs  # only the new session records
    second.close()
    assert shell.display_pub.publish == original


def test_a_session_needs_a_kernel(monkeypatch, tmp_path):
    monkeypatch.setattr("IPython.get_ipython", lambda: None)
    with pytest.raises(RuntimeError, match="requires an IPython kernel"):
        InteractiveReport(tmp_path / "x.ipynb")


def test_later_exports_replace_the_report_but_keep_other_files(session, shell, tmp_path):
    report_session, _ = session
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    destination = report_session.export(REPORT, project_root=tmp_path, preview=False)
    (destination / "notes.txt").write_text("mine")
    report_session.export(REPORT, project_root=tmp_path, preview=False)
    manifest = json.loads((destination / "manifest.json").read_text())
    assert (destination / "notes.txt").read_text() == "mine" and "notes.txt" in manifest["mixed_reason"]


def test_images_are_embedded_in_the_preview(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    (media / "plot.png").write_bytes(b"\x89PNG")
    seen = []
    import IPython.display
    original = IPython.display.display
    IPython.display.display = lambda obj: seen.append(obj)
    try:
        InteractiveReport._preview("![alt](media/plot.png) and ![x](media/missing.png)", tmp_path)
    finally:
        IPython.display.display = original
    assert "](data:image/png;base64," in seen[0].data and "](media/missing.png)" in seen[0].data



def test_a_subclass_can_change_what_write_and_export_make(session, shell, tmp_path, monkeypatch):
    seen = []

    def documents(notebook, destination, report, *, partial):
        seen.append(Path(destination))
        Path(destination).mkdir(parents=True, exist_ok=True)
        (Path(destination) / f"{report.slug}.md").write_text("mine\n")
        return []

    interactive, _ = session
    monkeypatch.setattr(interactive, "export_documents", documents)
    run(shell, SETUP, "setup")
    run(shell, INTRO, "intro")
    assert interactive.write(REPORT, tmp_path / "out") == []
    assert seen == [tmp_path / "out"] and (tmp_path / "out" / "demo.md").read_text() == "mine\n"
