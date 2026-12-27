"""Where `execute` may write: the local change to the template's output/input containment check.

The layout is this project's: the checkout sits inside the folder that holds the inputs (`input_root = ".."`)
and the reports write to `../exports/<id>`, beside the input folders.
"""
from pathlib import Path

import pytest

from deportation import runner
from deportation.runner import execute, output_allowed_inside

CONFIG = '''[reports.analysis-fake]
source = "fake_report.py"
slug = "ANALYSIS-FAKE"
title = "Fake report"
input_root = "{input_root}"
output_root = "{output_root}"
required_templates = []
'''


class PastTheCheck(Exception):
    """Raised by the stand-in adapter: `execute` accepted the destination."""


@pytest.fixture
def layout(tmp_path, monkeypatch):
    """data/ (the input root) holds parquet/ and the checkout code/; exports/ is beside them."""
    data = tmp_path / "data"
    project = data / "code"
    (project / "config").mkdir(parents=True)
    (project / "config/reports.toml").write_text(CONFIG.format(input_root="..", output_root="../exports"))
    (project / "fake_report.py").write_text('# %% tags=["parameters"]\nVALUE = 1\n')
    (data / "parquet").mkdir()

    def stop(*args, **kwargs):
        raise PastTheCheck

    monkeypatch.setattr(runner, "SnapshotAdapter", stop)
    return data, project


def run(project, output_root=None, input_root=None):
    return execute(project, report_id="analysis-fake", output_root=output_root, input_root=input_root, check_lock=False)


def test_the_configured_output_location_is_allowed_inside_the_input_root(layout):
    with pytest.raises(PastTheCheck):
        run(layout[1])  # ../exports/analysis-fake, the registry's output_root
    with pytest.raises(PastTheCheck):
        run(layout[1], output_root=Path("../exports"))


def test_the_project_checkout_is_allowed_inside_the_input_root(layout):
    with pytest.raises(PastTheCheck):
        run(layout[1], output_root=Path(".runs-scratch"))


@pytest.mark.parametrize("folder", ["parquet", "elsewhere", "exports-other", "."])
def test_any_other_folder_inside_the_input_root_is_refused(layout, folder):
    with pytest.raises(ValueError, match="must not contain each other"):
        run(layout[1], output_root=Path("..") / folder)


def test_a_destination_that_contains_the_input_root_is_refused(layout):
    project = layout[1]
    inputs = Path("../exports/analysis-fake/inputs")  # inside the configured destination, which then contains it
    with pytest.raises(ValueError, match="must not contain each other"):
        run(project, input_root=inputs)


def test_the_destination_may_not_be_the_input_root(layout):
    with pytest.raises(ValueError, match="must not contain each other"):
        run(layout[1], input_root=Path("../exports/analysis-fake"))


def test_a_project_that_is_its_own_input_root_stays_protected(layout):
    data, project = layout
    (project / "config/reports.toml").write_text(CONFIG.format(input_root=".", output_root="exports"))
    with pytest.raises(ValueError, match="must not contain each other"):
        run(project)  # exports/ is inside the project, which is the input root


def test_an_input_folder_inside_the_project_stays_protected(layout):
    data, project = layout
    (project / "config/reports.toml").write_text(CONFIG.format(input_root="inputs", output_root="inputs/out"))
    with pytest.raises(ValueError, match="must not contain each other"):
        run(project)


def test_the_rule_on_its_own(tmp_path):
    inputs, project, configured = tmp_path, tmp_path / "code", tmp_path / "exports"
    assert output_allowed_inside(project, inputs, configured / "r", configured)
    assert output_allowed_inside(project, inputs, project / "scratch" / "r", configured)
    assert not output_allowed_inside(project, inputs, tmp_path / "parquet" / "r", configured)
    assert not output_allowed_inside(project, inputs, tmp_path / "r", tmp_path)  # configured is the whole input root
    assert not output_allowed_inside(project, project, project / "r", project / "exports")  # the project is the input root
    assert not output_allowed_inside(project, tmp_path / "other", tmp_path / "other" / "r", tmp_path / "other" / "e")
