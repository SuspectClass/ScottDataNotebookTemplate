import json
import sys

import pytest

from notebook_project import cli


def test_vscode_keeps_other_settings(tmp_path):
    path = tmp_path / ".vscode" / "settings.json"
    path.parent.mkdir()
    path.write_text('{"editor.rulers": [120]}')
    cli.vscode(tmp_path)
    assert json.loads(path.read_text()) == {
        "editor.rulers": [120], **cli.VSCODE_SETTINGS, "python.defaultInterpreterPath": sys.executable}


def test_vscode_leaves_a_file_it_cannot_parse(tmp_path):
    path = tmp_path / ".vscode" / "settings.json"
    path.parent.mkdir()
    path.write_text("// mine\n{}")
    with pytest.raises(SystemExit):
        cli.vscode(tmp_path)
    assert path.read_text() == "// mine\n{}"


def test_the_command_writes_new_settings_under_the_project_root(tmp_path, capsys):
    assert cli.main(["--project-root", str(tmp_path), "vscode"]) == 0
    assert json.loads((tmp_path / ".vscode" / "settings.json").read_text()) == {
        **cli.VSCODE_SETTINGS, "python.defaultInterpreterPath": sys.executable}
    output = capsys.readouterr().out
    assert sys.executable in output
    assert all(extension in output for extension in cli.VSCODE_EXTENSIONS)
