"""The smoke run must not depend on a developer's untracked config/reports.local.toml."""

from pathlib import Path

from notebook_project import cli
from civic_notebook_tools.storage.guide import PARAMETER


def test_the_smoke_run_gives_the_guide_no_publication_to_look_up(monkeypatch, sample_root, tmp_path):
    seen = {}

    def fake_execute(root, **kwargs):
        seen.update(kwargs)
        return tmp_path

    monkeypatch.setattr(cli, "execute", fake_execute)
    monkeypatch.setattr(cli, "check_complete", lambda run: None)
    monkeypatch.setattr(cli, "_smoke", lambda root, run: Path(run))
    cli.smoke(sample_root)
    assert seen["parameters"] == {PARAMETER: ""}  # an empty address: the runner does not look one up
