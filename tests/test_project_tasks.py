import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "project_tasks", Path(__file__).resolve().parents[1] / "scripts" / "project_tasks.py")
assert _SPEC and _SPEC.loader
project_tasks = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(project_tasks)


def test_a_named_report_gives_its_notebook():
    assert [s.name for s in project_tasks.report_sources("saginaw-twp-analysis")] == ["saginaw_twp_flock_data_analysis.py"]


def test_no_report_gives_every_notebook_once():
    assert [s.name for s in project_tasks.report_sources()] == [
        "novi_flock_data_analysis.py", "saginaw_twp_flock_data_analysis.py"]


def test_unknown_report_names_the_choices():
    with pytest.raises(SystemExit, match="novi-analysis"):
        project_tasks.report_sources("nowhere")


def test_materialize_keeps_an_existing_notebook(tmp_path):
    notebook = tmp_path / "report.ipynb"
    notebook.write_text("edited")
    assert project_tasks.materialize(tmp_path / "report.py") == notebook
    assert notebook.read_text() == "edited"


def test_vscode_keeps_other_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(project_tasks, "CODE_DIR", tmp_path)
    path = tmp_path / ".vscode" / "settings.json"
    path.parent.mkdir()
    path.write_text('{"editor.rulers": [120]}')
    project_tasks.vscode()
    assert json.loads(path.read_text()) == {
        "editor.rulers": [120], **project_tasks.VSCODE_SETTINGS, "python.defaultInterpreterPath": sys.executable}


def test_vscode_leaves_a_file_it_cannot_parse(tmp_path, monkeypatch):
    monkeypatch.setattr(project_tasks, "CODE_DIR", tmp_path)
    path = tmp_path / ".vscode" / "settings.json"
    path.parent.mkdir()
    path.write_text("// mine\n{}")
    with pytest.raises(SystemExit):
        project_tasks.vscode()
    assert path.read_text() == "// mine\n{}"
