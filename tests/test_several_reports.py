"""A project with a second notebook: commands cover every report, and publishing does not pick one."""
import json

import pytest

from notebook_project import cli, publish_cli
from notebook_project.config import load_report
from notebook_project.runner import check_notebook_defaults
from notebook_project.storage.base import LocationError, StorageError
from notebook_project.storage.cli import report_settings
from notebook_project.storage.guide import guide_publication

SECOND = '''
[reports.turnout]
source = "notebooks/turnout.py"
slug = "turnout"
title = "Turnout"
input_root = "examples/data"
required_templates = []
'''


@pytest.fixture
def project(sample_root):
    config = sample_root / "config" / "reports.toml"
    config.write_text(config.read_text() + SECOND)
    (sample_root / "notebooks" / "turnout.py").write_text('# %% tags=["parameters"]\nVALUE = 1\n')
    return sample_root


def run(project, *argv):
    return cli.main(["--project-root", str(project), *argv])


def test_materialize_creates_every_notebook_and_keeps_existing_copies(project):
    edited = project / "notebooks" / "example_report.ipynb"
    edited.write_text("edited")
    assert run(project, "materialize") == 0
    assert edited.read_text() == "edited" and (project / "notebooks" / "turnout.ipynb").is_file()


def test_sync_covers_every_notebook_once(project):
    assert run(project, "sync") == 0
    assert sorted(p.name for p in (project / "notebooks").glob("*.ipynb")) == ["example_report.ipynb", "turnout.ipynb"]


@pytest.mark.parametrize("argv, expected", [([], ["synthetic-voting", "turnout"]), (["--report", "turnout"], ["turnout"])])
def test_execute_runs_every_report_unless_one_is_named(project, monkeypatch, argv, expected):
    ran = []
    monkeypatch.setattr(cli, "execute", lambda root, **kwargs: ran.append(kwargs["report_id"]) or project)
    monkeypatch.setattr(cli, "commit_summary", lambda exports: None)
    assert run(project, "execute", *argv) == 0
    assert ran == expected


def test_notebook_opens_every_report_and_passes_jupyter_its_arguments(project, monkeypatch):
    called = []
    monkeypatch.setattr(cli.subprocess, "run", lambda command, **kwargs: called.append(command))
    assert run(project, "notebook", "--no-browser") == 0
    assert [part.rsplit("/", 1)[-1] for part in called[-1][-3:]] == ["example_report.ipynb", "turnout.ipynb", "--no-browser"]


def test_other_commands_refuse_unknown_arguments(project):
    with pytest.raises(SystemExit):
        run(project, "execute", "--no-browser")


def test_publishing_does_not_pick_a_report_when_there_are_several(project):
    with pytest.raises(StorageError, match="Which report.*synthetic-voting, turnout"):
        report_settings(project, "config/reports.toml", None)
    assert report_settings(project, "config/reports.toml", "turnout")[0] == "turnout"


def parameters(project, name, cell):
    (project / "notebooks" / f"{name}.py").write_text(f'# %% tags=["parameters"]\n{cell}\n')


@pytest.mark.parametrize("cell, message", [
    ('REPORT_ID = "synthetic-voting"', "REPORT_ID is 'synthetic-voting', expected one of 'turnout'"),
    ('TEMPLATE_NOTEBOOK_PATH = "notebooks/example_report.ipynb"', "expected 'notebooks/turnout.ipynb'"),
    ('OUTPUT_ROOT = "exports/synthetic-voting"', "expected 'exports/turnout'"),
])
def test_a_copied_notebook_with_the_first_notebooks_defaults_is_refused(project, cell, message):
    parameters(project, "turnout", cell)
    with pytest.raises(ValueError, match=message):
        check_notebook_defaults(project, "config/reports.toml", load_report(project, "config/reports.toml", "turnout"))


def test_a_notebook_with_its_own_defaults_or_shared_by_a_variant_passes(project):
    parameters(project, "turnout", 'REPORT_ID = "turnout"\nOUTPUT_ROOT = "exports/turnout"\n'
                                   'TEMPLATE_NOTEBOOK_PATH = "notebooks/turnout.ipynb"')
    config = project / "config" / "reports.toml"
    config.write_text(config.read_text() + SECOND.replace("turnout]", "turnout-late]").replace('slug = "turnout"', 'slug = "late"'))
    for report in ("turnout", "turnout-late"):
        check_notebook_defaults(project, "config/reports.toml", load_report(project, "config/reports.toml", report))


def publish_by_hand(project, report_id):
    """A location that does not say which report it holds, with a publication of `report_id` in it."""
    folder = project / "published" / "shared"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"report_id": report_id}))
    (folder / "publication.json").write_text("{}")
    config = project / "config" / "reports.toml"
    config.write_text(config.read_text().replace("[reports.turnout]", '[reports.turnout]\nguide_location = "shared"')
                      + '\n[locations.shared]\nurl = "published/shared"\nmode = "update"\n')
    return config


def test_a_guide_does_not_link_to_another_reports_publication(project):
    config = publish_by_hand(project, "synthetic-voting")
    with pytest.raises(LocationError, match="holds a publication of the report 'synthetic-voting'"):
        guide_publication(config, project, "turnout")


def test_a_guide_may_link_where_a_renamed_report_published_under_its_old_id(project):
    config = publish_by_hand(project, "an-earlier-id")
    assert guide_publication(config, project, "turnout").endswith("publication.json")


def test_build_and_publish_refuses_another_reports_location_before_rebuilding(project, capsys):
    publish_by_hand(project, "synthetic-voting")
    exports = project / "exports" / "turnout"
    exports.mkdir(parents=True)
    (exports / "kept").write_text("x")
    code = publish_cli.main(["build-and-publish", "--project-root", str(project), "--report", "turnout", "--to", "shared"])
    assert code != 0 and "holds a publication of the report 'synthetic-voting'" in capsys.readouterr().err
    assert (exports / "kept").is_file()
