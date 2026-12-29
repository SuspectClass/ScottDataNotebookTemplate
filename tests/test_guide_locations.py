"""A report names its own guide location in its `[reports.<id>]` table, and `reports.local.toml` may change it"""

import pytest

from notebook_project.config import load_report
from notebook_project.storage import guide
from notebook_project.storage.base import LocationError
from tests.test_storage_cli import OFFICIAL, project, with_config  # noqa: F401  (project is a fixture)

LOCATIONS = OFFICIAL + '\n[locations.second]\nurl = "../published/second"\nmode = "update"\n'


def configured(project, guide_location=None, local=""):  # noqa: F811
    """The config with two locations; the demo report names `guide_location` when given; `local` is reports.local.toml."""
    config = with_config(project, LOCATIONS)
    if guide_location:
        config.write_text(config.read_text().replace("[reports.demo]\n", f'[reports.demo]\nguide_location = "{guide_location}"\n', 1))
    (config.parent / "reports.local.toml").write_text(local)
    return config


def test_a_report_names_its_own_guide_location(project):  # noqa: F811
    config = configured(project, "official")
    assert guide.guide_location(config, "demo") == "official"
    assert guide.guide_location(config, "other") is None  # another report has none
    assert load_report(project, "config/reports.toml", "demo").guide_location == "official"


def test_the_local_file_may_change_a_reports_guide_location(project):  # noqa: F811
    config = configured(project, "official", '[reports.demo]\nguide_location = "second"\n')
    assert guide.guide_location(config, "demo") == "second"
    assert guide.guide_publication(config, project, "demo").endswith("/published/second/publication.json")


def test_a_local_table_without_the_key_leaves_the_tracked_value(project):  # noqa: F811
    config = configured(project, "official", "[reports.demo]\n")
    assert guide.guide_location(config, "demo") == "official"


def test_the_local_file_may_change_nothing_else_of_a_report(project):  # noqa: F811
    config = configured(project, "official", '[reports.demo]\nsource = "elsewhere.py"\n')
    with pytest.raises(LocationError, match="may change only guide_location of a report, not source"):
        guide.guide_location(config, "demo")


def test_a_local_table_for_a_report_that_does_not_exist_is_refused(project):  # noqa: F811
    config = configured(project, "official", '[reports.dmeo]\nguide_location = "second"\n')
    with pytest.raises(LocationError, match="names report 'dmeo', which is not in config/reports.toml"):
        guide.guide_location(config, "demo")


def test_a_project_wide_guide_location_is_refused(project):  # noqa: F811
    config = with_config(project, LOCATIONS)
    config.write_text(config.read_text().replace("[storage]\n", '[storage]\nguide_location = "official"\n', 1))
    with pytest.raises(LocationError, match=r"\[storage\] guide_location is no longer used"):
        guide.guide_location(config, "demo")


def test_a_report_with_none_has_no_guide_location(project):  # noqa: F811
    assert guide.guide_location(with_config(project, LOCATIONS), "demo") is None


def test_a_guide_location_that_holds_another_report_is_refused(project):  # noqa: F811
    config = configured(project, "official")
    config.write_text(config.read_text().replace("[locations.official]\n", "[locations.official]\nreport = \"other\"\n"))
    with pytest.raises(LocationError, match="names 'official', which holds the report 'other'"):
        guide.guide_publication(config, project, "demo")
