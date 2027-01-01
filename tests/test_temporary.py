import tempfile

import pytest

from notebook_project import cli
from notebook_project.commands import main


@pytest.fixture
def tmpdir_is(monkeypatch):
    def set_to(value):
        monkeypatch.setenv("TMPDIR", str(value))
        monkeypatch.setattr(tempfile, "tempdir", None)  # it is worked out once per process
    return set_to


def test_commands_refuse_a_tmpdir_that_would_be_passed_over(tmp_path, tmpdir_is, capsys):
    tmpdir_is(tmp_path / "unmounted")
    assert cli.main(["--project-root", str(tmp_path), "versions"]) == 2
    assert main(["execute", "--project-root", str(tmp_path)]) == 2
    assert main(["reproduce", "--project-root", str(tmp_path), str(tmp_path)]) == 2
    assert main(["reproduce-published", "--from", "./x"]) == 2
    assert capsys.readouterr().err.count("cannot be used") == 4
