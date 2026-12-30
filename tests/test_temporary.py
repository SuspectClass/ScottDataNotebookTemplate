import tempfile

import pytest

from notebook_project import cli, publish_cli, reproduce


@pytest.fixture
def tmpdir_is(monkeypatch):
    def set_to(value):
        monkeypatch.setenv("TMPDIR", str(value))
        monkeypatch.setattr(tempfile, "tempdir", None)  # it is worked out once per process
    return set_to


def test_commands_refuse_a_tmpdir_that_would_be_passed_over(tmp_path, tmpdir_is, capsys):
    tmpdir_is(tmp_path / "unmounted")
    assert cli.main(["--project-root", str(tmp_path), "smoke"]) == 2
    assert reproduce.main(["--project-root", str(tmp_path), "run", str(tmp_path)]) == 2
    assert publish_cli.main(["reproduce-published", "--from", "./x"]) == 2
    assert capsys.readouterr().err.count("cannot be used") == 3
