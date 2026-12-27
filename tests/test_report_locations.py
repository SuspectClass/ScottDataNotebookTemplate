"""A location says which report it holds: `publications` reads one from the other and refuses a mismatch."""
import pytest

from notebook_project.storage.base import LocationError
from notebook_project.storage.cli import locate
from notebook_project.storage.locations import Location
from tests.test_storage_cli import project, run  # noqa: F401  (project is a fixture)
from tests.test_storage_publication import make_folder

LOCATIONS = {
    "demo-test": Location("a", name="demo-test", report="demo"),
    "demo-release": Location("b", name="demo-release", report="demo"),
    "other-test": Location("c", name="other-test", report="other"),
    "shared": Location("d", name="shared"),
}


@pytest.mark.parametrize("command, report, choice, default, expected", [
    ("push", None, "demo-release", None, ("demo", "demo-release")),
    ("push", "demo", "demo-test", None, ("demo", "demo-test")),  # agreeing is fine
    ("verify", "other", None, "demo-test", ("other", "other-test")),  # the one location that declares it
    ("verify", "demo", None, "demo-release", ("demo", "demo-release")),  # of several, the default
    ("push", None, None, "other-test", ("other", None)),
    ("push", "third", None, "shared", ("third", None)),  # no location declares it: the default, as before
    ("push", "demo", "../rehearsal", None, ("demo", "../rehearsal")),
    ("push", "other", "shared", None, ("other", "shared")),
    ("push", None, None, None, (None, None)),
])
def test_the_report_and_location_fill_each_other_in(command, report, choice, default, expected):
    assert locate(command, report, choice, LOCATIONS, default) == expected


@pytest.mark.parametrize("command, report, choice, default, text", [
    ("push", "demo", "other-test", None, "holds the report 'other', not 'demo'"),
    ("push", "demo", None, None, "Several locations declare the report 'demo'.*choose one with --to"),
    ("pull", "third", None, "demo-test", "No location declares the report 'third'.*--from"),
])
def test_a_wrong_or_ambiguous_location_is_refused(command, report, choice, default, text):
    with pytest.raises(LocationError, match=text):
        locate(command, report, choice, LOCATIONS, default)


def _declare(project, report):  # noqa: F811
    config = project / "config" / "reports.toml"
    config.write_text(config.read_text().replace("[locations.official]\n", f'[locations.official]\nreport = "{report}"\n'))


def test_the_commands_refuse_another_reports_location(project, capsys, tmp_path):  # noqa: F811
    _declare(project, "other")
    assert run(project, "--report", "demo", "push", "--to", "official") == 1
    assert "holds the report 'other'" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()


def test_a_push_over_another_reports_publication_is_refused(project, capsys, tmp_path):  # noqa: F811
    make_folder(project / "exports" / "demo", manifest_extra={"report_id": "demo"})
    assert run(project, "push") == 0
    published = (tmp_path / "published" / "official" / "publication.json").read_bytes()
    config = project / "config" / "reports.toml"
    config.write_text(config.read_text().replace("demo", "renamed"))
    make_folder(project / "exports" / "renamed", manifest_extra={"report_id": "renamed"})
    capsys.readouterr()
    assert run(project, "push") == 1
    assert "holds a publication of the report 'demo', not 'renamed'" in capsys.readouterr().err
    assert (tmp_path / "published" / "official" / "publication.json").read_bytes() == published
    assert run(project, "push", "--replaces", "someone-else") == 1  # the old id has to be the one published there
    assert (tmp_path / "published" / "official" / "publication.json").read_bytes() == published

    assert run(project, "push", "--replaces", "demo") == 0
    assert run(project, "verify") == 0
    assert run(project, "push") == 0  # the location now holds the new id, so no flag is needed again
