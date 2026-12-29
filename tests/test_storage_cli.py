"""The publications commands: named locations, history, rollback, errors."""

import io
import json
import shutil
import urllib.error
from email.message import Message

import pytest

from notebook_project.storage import cli, locations
from notebook_project.storage.bootstrap import REPOSITORY
from notebook_project.storage.locations import LocationError, load_locations, resolve
from tests.test_storage_publication import REPORT, TABLE, make_folder

CONFIG = """
[reports.demo]
source = "notebooks/demo.py"
slug = "demo"
title = "Demo"
input_root = "../data"
required_templates = []

[locations.official]
url = "../published/official"
mode = "update"
report = "demo"

[locations.releases]
url = "../published/releases"
mode = "new"
"""


@pytest.fixture
def project(tmp_path):
    code = tmp_path / "code"
    (code / "config").mkdir(parents=True)
    (code / "config" / "reports.toml").write_text(CONFIG)
    make_folder(code / "exports" / "demo")
    return code


def run(project, *argv):
    """A command that names no location says which report it means; `official` declares it."""
    names = {"--from", "--report"} if "pull" in argv else {"--to", "--from", "--at", "--report"}  # pull's --to is a folder
    report = [] if names & set(argv) else ["--report", "demo"]
    return cli.main(["--project-root", str(project), *report, *argv])


def test_push_by_report_then_pull_it_back(project, capsys, tmp_path):
    assert run(project, "push") == 0
    assert "3 written, 0 unchanged" in capsys.readouterr().out
    assert (tmp_path / "published" / "official" / "publication.json").is_file()

    assert run(project, "pull", "--to", str(tmp_path / "pulled")) == 0
    assert "every file matched its published hash" in capsys.readouterr().out
    assert (tmp_path / "pulled" / REPORT).read_bytes() == (project / "exports" / "demo" / REPORT).read_bytes()
    assert run(project, "verify") == 0


def test_push_without_a_folder_uses_the_reports_sealed_exports(project, capsys, tmp_path):
    assert run(project, "push") == 0
    out = capsys.readouterr().out
    assert "/exports/demo" in out and "../" not in out

    shutil.rmtree(project / "exports" / "demo")
    assert run(project, "push") == 1
    assert "Nothing sealed to publish" in capsys.readouterr().err


def test_pushing_again_without_changes_writes_nothing(project, capsys):
    run(project, "push")
    capsys.readouterr()
    run(project, "push")
    assert "0 written, 3 unchanged" in capsys.readouterr().out


def test_versions_and_rollback(project, capsys, tmp_path):
    run(project, "push")
    make_folder(project / "exports" / "demo", {REPORT: b"report v2", TABLE: b"a\t1\n"})
    run(project, "push")
    capsys.readouterr()
    assert run(project, "list") == 0
    listing = capsys.readouterr().out.splitlines()
    assert [line.split()[-1] for line in listing] == ["v2", "v1"]
    assert listing[0].split()[0] > listing[1].split()[0]  # the date comes first, newest first
    assert run(project) == 0  # no subcommand lists too
    assert capsys.readouterr().out.splitlines() == listing

    assert run(project, "rollback", "v1") == 0
    assert "back to v1" in capsys.readouterr().out
    assert (tmp_path / "published" / "official" / REPORT).read_bytes() == b"report"
    assert run(project, "list") == 0
    assert "restored from v1" in capsys.readouterr().out
    assert run(project, "verify") == 0


def test_verify_notes_files_the_publication_does_not_list_without_failing(project, capsys, tmp_path):
    run(project, "push")
    capsys.readouterr()
    assert run(project, "verify") == 0
    assert "in the location" not in capsys.readouterr().out
    (tmp_path / "published" / "official" / "notes.txt").write_text("someone's note")
    assert run(project, "verify") == 0
    out = capsys.readouterr().out
    assert out.startswith("OK: the location matches its publication.")
    assert "in the location but not in its publication: notes.txt" in out


def test_a_publication_can_be_named_by_its_date_and_time(project, capsys, tmp_path):
    run(project, "push")
    make_folder(project / "exports" / "demo", {REPORT: b"report v2", TABLE: b"a\t1\n"})
    run(project, "push")
    capsys.readouterr()
    run(project, "list")
    first_date = capsys.readouterr().out.splitlines()[1].split()[0]  # when v1 was published

    assert run(project, "rollback", first_date) == 0
    assert "back to v1" in capsys.readouterr().out
    assert run(project, "pull", "--version", first_date, "--to", str(tmp_path / "old")) == 0
    assert (tmp_path / "old" / REPORT).read_bytes() == b"report"

    assert run(project, "rollback", "2") == 1  # the start of every date: more than one publication
    assert "matches 3 publications" in capsys.readouterr().err
    assert run(project, "rollback", "1999-01-01") == 1
    assert "No publication has the version or date '1999-01-01'" in capsys.readouterr().err


def test_snapshots_are_listed_newest_first_and_can_be_pulled_listed_and_verified_by_name(
        project, monkeypatch, capsys, tmp_path):
    names = iter(["demo-20261129T100000Z", "demo-20261129T110000Z"])
    monkeypatch.setattr(locations, "new_name", lambda report_id, now=None: next(names))
    run(project, "push", "--to", "releases")
    make_folder(project / "exports" / "demo", {REPORT: b"report v2", TABLE: b"a\t1\n"})
    run(project, "push", "--to", "releases")
    capsys.readouterr()

    assert run(project, "snapshots", "--at", "releases") == 0
    assert capsys.readouterr().out.split() == ["demo-20261129T110000Z", "demo-20261129T100000Z"]
    older = "demo-20261129T100000Z"
    assert run(project, "pull", "--from", "releases", "--snapshot", older, "--to", str(tmp_path / "older")) == 0
    assert (tmp_path / "older" / REPORT).read_bytes() == b"report"
    assert run(project, "pull", "--from", "releases", "--to", str(tmp_path / "newest")) == 0
    assert (tmp_path / "newest" / REPORT).read_bytes() == b"report v2"
    capsys.readouterr()
    assert run(project, "list", "--at", "releases", "--snapshot", older) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1  # a snapshot holds one publication
    assert run(project, "verify", "--at", "releases", "--snapshot", older) == 0


def test_snapshot_commands_refuse_what_does_not_make_sense(project, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(locations, "new_name", lambda report_id, now=None: "demo-20261129T100000Z")
    run(project, "push", "--to", "releases")
    run(project, "push")
    capsys.readouterr()

    assert run(project, "snapshots", "--at", "official") == 1  # updated in place: no snapshots
    assert "not snapshots" in capsys.readouterr().err
    assert run(project, "list", "--at", "official", "--snapshot", "demo-20261129T100000Z") == 1
    assert "not snapshots" in capsys.readouterr().err
    assert run(project, "verify", "--at", "releases", "--snapshot", "demo-1999") == 1
    assert "No snapshot 'demo-1999' at releases" in capsys.readouterr().err
    assert run(project, "rollback", "v1", "--at", "releases") == 1  # a snapshot is never changed
    assert "never changed" in capsys.readouterr().err
    assert run(project, "snapshots", "--at", str(tmp_path / "published" / "empty")) == 1  # a folder: updated in place
    capsys.readouterr()


def test_a_new_location_with_no_snapshots_says_so(project, capsys, tmp_path):
    assert run(project, "snapshots", "--at", "releases") == 0
    assert "No snapshots of demo at releases" in capsys.readouterr().out


def test_a_new_location_gets_a_fresh_folder_each_push_and_pull_takes_the_newest(project, monkeypatch, capsys, tmp_path):
    names = iter(["demo-20261129T100000Z", "demo-20261129T110000Z"])
    monkeypatch.setattr(locations, "new_name", lambda report_id, now=None: next(names))
    run(project, "push", "--to", "releases")
    make_folder(project / "exports" / "demo", {REPORT: b"report v2", TABLE: b"a\t1\n"})
    run(project, "push", "--to", "releases")
    base = tmp_path / "published" / "releases"
    assert sorted(p.name for p in base.iterdir()) == ["demo-20261129T100000Z", "demo-20261129T110000Z"]

    capsys.readouterr()
    assert run(project, "pull", "--from", "releases", "--to", str(tmp_path / "pulled")) == 0
    assert (tmp_path / "pulled" / REPORT).read_bytes() == b"report v2"
    assert "demo-20261129T110000Z" in capsys.readouterr().out


def test_a_folder_can_be_given_instead_of_a_name(project, tmp_path):
    other = tmp_path / "elsewhere"
    assert run(project, "push", "--to", str(other)) == 0
    assert (other / "publication.json").is_file()


def test_a_local_file_adds_and_overrides_locations(project):
    (project / "config" / "reports.local.toml").write_text(
        '[locations.mine]\nurl = "../mine"\nmode = "update"\n[locations.official]\nurl = "../elsewhere"\n')
    found = load_locations(project / "config" / "reports.toml")
    assert found["mine"].url == "../mine"
    assert found["official"].url == "../elsewhere" and found["official"].mode == "update"  # mode kept from the base


def test_resolving_a_location(project):
    found = load_locations(project / "config" / "reports.toml")
    assert resolve("releases", found).mode == "new"
    assert resolve("/some/folder", found).url == "/some/folder"
    assert resolve("./folder", found).url == "./folder" and resolve("../x", found).mode == "update"
    assert resolve("gdrive:abc", found).url == "gdrive:abc"
    with pytest.raises(LocationError, match=r"Unknown location 'offical' \(defined: official, releases\).*\./offical"):
        resolve("offical", found)
    with pytest.raises(LocationError, match=r"No location given \(defined: official, releases\)"):
        resolve(None, found)


@pytest.mark.parametrize("argv", [["push"], ["list"], [], ["verify"], ["lock"], ["rollback", "v1"]])
def test_no_location_is_picked_for_a_command_that_names_none(project, capsys, tmp_path, argv):
    assert cli.main(["--project-root", str(project), *argv]) == 1
    assert "Which location?" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()


@pytest.mark.parametrize("setting", ["default", "data_default"])
@pytest.mark.parametrize("file", ["reports.toml", "reports.local.toml"])
def test_a_config_that_still_sets_a_default_is_refused(project, setting, file):
    path = project / "config" / file
    before = path.read_text() if path.exists() else ""
    path.write_text(before + f'\n[storage]\n{setting} = "official"\n')
    with pytest.raises(LocationError, match=rf"\[storage\] {setting} is no longer used"):
        load_locations(project / "config" / "reports.toml")


def test_a_host_that_is_not_available_yet_is_an_error(project, capsys):
    assert run(project, "push", "--to", "s3:abc123") == 1
    assert "not available yet" in capsys.readouterr().err


def test_a_run_made_by_another_report_is_not_published_as_this_one(project, capsys, tmp_path):
    make_folder(project / "exports" / "demo", manifest_extra={"report_id": "other"})
    assert run(project, "push") == 1
    assert "was made by the report 'other', not 'demo'" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()  # nothing was created at the location
    make_folder(project / "exports" / "demo", manifest_extra={"report_id": "demo"})
    assert run(project, "push") == 0


def test_publishing_a_dirty_run_is_refused_with_a_message(project, capsys, tmp_path):
    make_folder(project / "exports" / "demo", clean=False)
    assert run(project, "push") == 1
    assert "clean Git tree" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()  # nothing was created at the location
    assert run(project, "push", "--allow-dirty") == 0


def test_pulling_from_a_location_with_nothing_published_is_an_error(project, capsys, tmp_path):
    assert run(project, "pull", "--to", str(tmp_path / "pulled")) == 1
    assert "Nothing has been published" in capsys.readouterr().err
    assert not (tmp_path / "pulled").exists()


OFFICIAL = '[locations.official]\nurl = "../published/official"\nmode = "update"\nreport = "demo"\n'


def with_config(project, official):
    (project / "config" / "reports.toml").write_text(CONFIG.replace(OFFICIAL, official))
    return project / "config" / "reports.toml"


def test_a_publication_records_where_its_input_data_is_published(project, capsys, tmp_path):
    with_config(project, OFFICIAL + 'data = "source-data"\n\n[locations.source-data]\n'
                'url = "../published/source-data"\nmode = "update"\n')
    (tmp_path / "published" / "source-data").mkdir(parents=True)
    assert run(project, "push") == 1  # nothing is published at source-data yet
    assert "Nothing has been published" in capsys.readouterr().err
    assert not (tmp_path / "published" / "official").exists()

    (tmp_path / "published" / "source-data" / "data-publication.json").write_text("{}")
    assert run(project, "push") == 0
    record = json.loads((tmp_path / "published" / "official" / "publication.json").read_text())
    assert record["data"] == {"url": "../published/source-data", "record_id": "data-publication.json",
                              "download_url": (tmp_path / "published" / "source-data").resolve().as_uri() + "/{id}"}


def test_a_data_location_must_be_defined_and_updated_in_place(project, tmp_path):
    config = with_config(project, OFFICIAL + 'data = "nowhere"\n')
    with pytest.raises(LocationError, match="'nowhere' as its data, which is not defined"):
        load_locations(config)
    with_config(project, OFFICIAL + 'data = "releases"\n')
    assert run(project, "push") == 1  # releases makes a new folder per push
    assert not (tmp_path / "published" / "official").exists()


class Page(io.BytesIO):
    """What a web server answers with: a body and a content type."""

    def __init__(self, body: bytes, kind: str):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = kind


def readable(request):
    return Page(b"#!/bin/sh\n", "application/octet-stream")


def sign_in_page(request):
    return Page(b"<!doctype html><title>Sign in</title>", "text/html; charset=utf-8")


def not_found(request):
    raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)  # type: ignore[arg-type]


def test_a_push_prints_the_one_line_that_reproduces_it_and_writes_no_script_beside_it(
        project, capsys, tmp_path, monkeypatch):
    monkeypatch.setattr("notebook_project.storage.cli.head_commit", lambda code_dir: "c0ffee1")
    monkeypatch.setattr("notebook_project.storage.preflight.open_url", readable)
    assert run(project, "push") == 0
    out = capsys.readouterr().out
    published = tmp_path / "published" / "official"
    assert (f"curl -fsSL 'https://raw.githubusercontent.com/{REPOSITORY}/c0ffee1/scripts/bootstrap.sh' "
            f"| sh -s -- c0ffee1 '{published.resolve().as_uri()}/publication.json'") in out
    assert not (published / "bootstrap.sh").exists()
    assert run(project, "push") == 0
    assert "0 written, 3 unchanged" in capsys.readouterr().out
    assert run(project, "verify") == 0


def test_a_push_without_a_git_checkout_prints_no_line(project, capsys):
    assert run(project, "push") == 0
    assert "curl" not in capsys.readouterr().out


def test_a_push_warns_last_about_what_would_stop_the_one_line_working_for_others(
        project, capsys, tmp_path, monkeypatch):
    monkeypatch.setattr("notebook_project.storage.cli.head_commit", lambda code_dir: "c0ffee1")
    monkeypatch.setattr("notebook_project.storage.preflight.open_url", not_found)
    assert run(project, "push", "--allow-dirty") == 0
    out = capsys.readouterr().out.rstrip().splitlines()
    assert ("Warning:  The script cannot be fetched from GitHub (HTTP 404); the repository must be public "
            "and the commit pushed") in out
    assert out[-1].startswith("Warning:  The run read input files but no data is published")  # the demo has no data
    assert any(line.startswith("  curl -fsSL") for line in out[:-1])
    assert any(line.startswith("Warning:  Commit c0ffee1") for line in out)  # not on a remote branch of this repository
    monkeypatch.setattr("notebook_project.storage.preflight.open_url", readable)
    assert run(project, "push", "--allow-dirty") == 0
    out = capsys.readouterr().out
    assert "(HTTP 404)" not in out and "Warning:  Commit abc123" in out  # the demo run's commit is not here either


def test_a_location_may_ignore_files_and_publish_copies(project):
    (project / "config" / "reports.local.toml").write_text(
        '[locations.official]\nignore = ["flyer.pdf"]\n[locations.official.copies]\n"old.docx" = "new.docx"\n')
    found = load_locations(project / "config" / "reports.toml")
    official = found["official"]
    assert official.ignore == ("flyer.pdf",) and official.copies == (("old.docx", "new.docx"),)
    assert official.leave_alone == {"flyer.pdf", "old.docx"}
    assert found["releases"].ignore == () and found["releases"].copies == ()


@pytest.mark.parametrize("setting, message", [
    ('ignore = "flyer.pdf"', "ignore must be a list of file names"),
    ('ignore = [1]', "ignore must be a list of file names"),
    ('copies = ["a"]', "copies must map an extra file name"),
    ('copies = { "a.docx" = "a.docx" }', "differs from the file it copies"),
    ('copies = { "dir/a.docx" = "b.docx" }', "must be a plain file name"),
])
def test_ignore_and_copies_are_checked(project, setting, message):
    (project / "config" / "reports.local.toml").write_text(f"[locations.official]\n{setting}\n")
    with pytest.raises(LocationError, match=message):
        load_locations(project / "config" / "reports.toml")


def test_a_push_writes_a_locations_copies_and_leaves_its_ignored_files_unreported(project, capsys, tmp_path):
    (project / "config" / "reports.local.toml").write_text(
        f'[locations.official]\nignore = ["flyer.pdf"]\n[locations.official.copies]\n"old-name.md" = "{REPORT}"\n')
    place = tmp_path / "published" / "official"
    place.mkdir(parents=True)
    (place / "flyer.pdf").write_bytes(b"by hand")
    assert run(project, "push") == 0
    out = capsys.readouterr().out
    assert "Also published as:" in out and "old-name.md" in out
    assert "No longer published" not in out
    assert (place / "old-name.md").read_bytes() == (place / REPORT).read_bytes()
    assert run(project, "verify") == 0
    assert "not in its publication" not in capsys.readouterr().out
