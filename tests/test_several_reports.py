"""A project with a second notebook: commands cover every report, and publishing does not pick one."""
import json
import subprocess

import pytest

from notebook_project.commands import main
from notebook_project.config import load_report
from notebook_project.runner import ProjectRunner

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
    return main([argv[0], "--project-root", str(project), *argv[1:]])


def test_materialize_creates_every_notebook_and_keeps_existing_copies(project):
    edited = project / "notebooks" / "example_report.ipynb"
    edited.write_text("edited")
    assert run(project, "materialize") == 0
    assert edited.read_text() == "edited" and (project / "notebooks" / "turnout.ipynb").is_file()


def test_materialize_of_one_report_writes_beside_its_own_source(project):
    """A second report's copy must not take the first notebook's name: `jupytext --sync` would then
    write it over the first notebook's source."""
    assert run(project, "materialize", "--report", "turnout") == 0
    assert (project / "notebooks" / "turnout.ipynb").is_file()
    assert not (project / "notebooks" / "example_report.ipynb").exists()


def test_sync_covers_every_notebook_once(project):
    assert run(project, "sync") == 0
    assert sorted(p.name for p in (project / "notebooks").glob("*.ipynb")) == ["example_report.ipynb", "turnout.ipynb"]


def test_notebook_opens_every_report_and_passes_jupyter_its_arguments(project, monkeypatch):
    called = []
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: called.append(command))
    assert run(project, "notebook", "--no-browser") == 0
    assert [part.rsplit("/", 1)[-1] for part in called[-1][-3:]] == ["example_report.ipynb", "turnout.ipynb", "--no-browser"]


def test_other_commands_refuse_unknown_arguments(project):
    with pytest.raises(SystemExit):
        run(project, "sync", "--no-browser")


def parameters(project, name, cell):
    (project / "notebooks" / f"{name}.py").write_text(f'# %% tags=["parameters"]\n{cell}\n')


def test_a_notebook_with_its_own_defaults_or_shared_by_a_variant_passes(project):
    parameters(project, "turnout", 'REPORT_ID = "turnout"\nOUTPUT_ROOT = "exports/turnout"\n'
                                   'TEMPLATE_NOTEBOOK_PATH = "notebooks/turnout.ipynb"')
    config = project / "config" / "reports.toml"
    config.write_text(config.read_text() + SECOND.replace("turnout]", "turnout-late]").replace('slug = "turnout"', 'slug = "late"'))
    for report in ("turnout", "turnout-late"):
        ProjectRunner(project).check_notebook(load_report(project, "config/reports.toml", report))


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


def test_build_and_publish_refuses_another_reports_location_before_rebuilding(project, capsys):
    config = publish_by_hand(project, "synthetic-voting")
    # An updated location names its report, or it is refused for that before the publication is looked at.
    config.write_text(config.read_text().replace('url = "published/shared"\n', 'url = "published/shared"\nreport = "turnout"\n'))
    exports = project / "exports" / "turnout"
    exports.mkdir(parents=True)
    (exports / "kept").write_text("x")
    code = main(["build-and-publish", "--project-root", str(project), "--report", "turnout", "--to", "shared"])
    assert code != 0 and "holds a publication of the report 'synthetic-voting'" in capsys.readouterr().err
    assert (exports / "kept").is_file()
