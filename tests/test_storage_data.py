"""`poe data`: publish the report's input data and fetch it back, checked."""

import json

import pytest

from notebook_project.storage import LocalStorage
from notebook_project.storage.data import DATA_PUBLICATION, plan_data, publish_data, pull_data
from notebook_project.storage.data_cli import main
from notebook_project.storage.base import sha256_hex
from notebook_project.storage.publication import PublishError
from tests.test_storage_cli import CONFIG
from tests.test_storage_publication import make_folder

DATA_CONFIG = CONFIG.replace('report = "demo"\n', 'report = "demo"\ndata = "source-data"\n') + """
[locations.source-data]
url = "../published/source-data"
mode = "update"
"""


@pytest.fixture
def project(tmp_path):
    code = tmp_path / "code"
    (code / "config").mkdir(parents=True)
    (code / "config" / "reports.toml").write_text(DATA_CONFIG)
    data = tmp_path / "data"
    data.mkdir()
    (data / "a.csv").write_text("a,1\n")
    (data / "b.csv").write_text("b,2\n")
    (data / "notes.txt").write_text("not an input: the run did not read it")
    seal_run(code, tmp_path)
    return code


def seal_run(project, tmp_path):
    """The exports of a run that read a.csv and b.csv as they are now."""
    inputs = {name: sha256_hex((tmp_path / "data" / name).read_bytes()) for name in ("a.csv", "b.csv")}
    make_folder(project / "exports" / "demo", manifest_extra={"inputs": inputs})


def run(project, *argv):
    report = [] if "--report" in argv or "--for-publication" in argv else ["--report", "demo"]
    return main(["--project-root", str(project), *report, *argv])


def test_data_is_not_published_for_a_run_made_by_another_report(project, capsys, tmp_path):
    make_folder(project / "exports" / "demo", manifest_extra={"report_id": "other", "inputs": {"a.csv": "00"}})
    assert run(project, "push", "--yes") == 1
    assert "was made by the report 'other', not 'demo'" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()


def test_push_publishes_only_the_inputs_and_pull_restores_them_checked(project, capsys, tmp_path):
    assert run(project, "push", "--yes") == 0
    out = capsys.readouterr().out
    assert "Files:     2 (0.0 MB; 2 written, 0 unchanged)" in out and "Location:  source-data" in out
    published = tmp_path / "published" / "source-data"
    assert sorted(p.name for p in published.iterdir() if p.is_file()) == ["a.csv", "b.csv", DATA_PUBLICATION]
    record = json.loads((published / DATA_PUBLICATION).read_text())
    assert record["report"] == "demo"
    assert {f["path"]: f["sha256"] for f in record["files"]} == {
        "a.csv": sha256_hex(b"a,1\n"), "b.csv": sha256_hex(b"b,2\n")}

    assert run(project, "pull", "--to", str(tmp_path / "pulled")) == 0
    assert "every file matched its published hash" in capsys.readouterr().out
    assert (tmp_path / "pulled" / "a.csv").read_bytes() == b"a,1\n"
    assert not (tmp_path / "pulled" / "notes.txt").exists()


def test_pushing_again_uploads_only_what_changed(project, capsys, tmp_path):
    run(project, "push", "--yes")
    capsys.readouterr()
    run(project, "push", "--yes")
    assert "0 written, 2 unchanged" in capsys.readouterr().out
    (tmp_path / "data" / "b.csv").write_text("b,22\n")
    seal_run(project, tmp_path)
    run(project, "push", "--yes")
    assert "1 written, 1 unchanged" in capsys.readouterr().out
    store = LocalStorage(tmp_path / "published" / "source-data")
    assert [v.id for v in store.versions("b.csv")] == ["v1", "v2"] and [v.id for v in store.versions("a.csv")] == ["v1"]


def test_a_dry_run_says_what_would_be_uploaded_and_writes_nothing(project, capsys, tmp_path):
    published = tmp_path / "published" / "source-data"
    assert run(project, "push", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "2 would be written, 0 unchanged" in out and "would write: a.csv" in out
    assert f"Data:      {(tmp_path / 'data').resolve()}" in out and "Dry run: nothing was published" in out
    assert not published.exists() or not any(published.iterdir())

    run(project, "push", "--yes")
    (tmp_path / "data" / "b.csv").write_text("b,22\n")
    seal_run(project, tmp_path)
    capsys.readouterr()
    assert run(project, "push", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "1 would be written, 1 unchanged" in out and "would write: b.csv" in out
    assert [v.id for v in LocalStorage(published).versions("b.csv")] == ["v1"]


def test_data_under_an_unredacted_folder_is_refused_and_nothing_is_written(project, capsys, tmp_path):
    (tmp_path / "data" / ".unredacted").write_text("raw data")
    assert run(project, "push", "--yes") == 1
    assert "marked .unredacted" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()


def test_without_a_terminal_or_yes_nothing_is_published(project, capsys, tmp_path):
    assert run(project, "push") == 1  # pytest has no terminal
    assert "pass --yes" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()


def test_a_confirmation_can_be_given_or_refused(project, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    asked: list[str] = []

    def decline(prompt):
        asked.append(prompt)
        return "n"

    monkeypatch.setattr("builtins.input", decline)
    assert run(project, "push") == 1
    assert f"from {(tmp_path / 'data').resolve()} to source-data? " in asked[0]
    assert "Nothing was published." in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert run(project, "push") == 0
    assert (tmp_path / "published" / "source-data" / "a.csv").is_file()


def test_a_pull_that_does_not_check_out_leaves_nothing(project, capsys, tmp_path):
    run(project, "push", "--yes")
    (tmp_path / "published" / "source-data" / "b.csv").write_text("tampered\n")
    capsys.readouterr()
    assert run(project, "pull", "--to", str(tmp_path / "pulled")) == 1
    assert "b.csv differs from the data publication" in capsys.readouterr().err
    assert not (tmp_path / "pulled").exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".pulled")] == []  # no partial folder either


def test_a_pull_needs_a_new_or_empty_destination_and_a_publication(project, capsys, tmp_path):
    assert run(project, "pull", "--to", str(tmp_path / "pulled")) == 1  # nothing published yet
    assert "Nothing has been published at" in capsys.readouterr().err
    run(project, "push", "--yes")
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("x")
    assert run(project, "pull", "--to", str(tmp_path / "full")) == 1
    assert "new or empty" in capsys.readouterr().err
    (tmp_path / "empty").mkdir()
    assert run(project, "pull", "--to", str(tmp_path / "empty")) == 0  # an empty folder is filled


def test_the_location_comes_from_the_reports_location_or_the_command_line(project, capsys, tmp_path):
    assert run(project, "push", "--yes", "--to", "official") == 0  # a named location instead of the report's data
    assert (tmp_path / "published" / "official" / "a.csv").is_file()
    assert run(project, "push", "--yes", "--to", "releases") == 1  # a new folder per push makes no sense for data
    assert "updated in place" in capsys.readouterr().err
    (project / "config" / "reports.toml").write_text(CONFIG)  # the report's location names no data
    capsys.readouterr()
    assert run(project, "push", "--yes") == 1
    assert "no location that declares report = 'demo' has a `data` entry; name one with --to" in capsys.readouterr().err


def test_no_matching_inputs_is_an_error(tmp_path):
    with pytest.raises(PublishError, match="read no input files"):
        plan_data(tmp_path, [])


def test_a_push_lists_the_location_once_instead_of_looking_up_each_file(tmp_path):
    class Counting(LocalStorage):
        looked_up: list[str] = []

        def stat(self, path):
            self.looked_up.append(path)
            return super().stat(path)

    data = tmp_path / "data"
    data.mkdir()
    for name in "abcde":
        (data / f"{name}.csv").write_text(f"{name}\n")
    store = Counting(tmp_path / "loc")
    files = plan_data(data, sorted(data.glob("*.csv")))
    publish_data(files, store, report="demo")
    publish_data(files, store, report="demo")
    assert set(Counting.looked_up) <= {DATA_PUBLICATION}  # each lookup is a request to the location


def test_a_publication_that_is_unchanged_keeps_its_record(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "a.csv").write_text("a,1\n")
    store = LocalStorage(tmp_path / "loc")
    files = plan_data(data, [data / "a.csv"])
    first = publish_data(files, store, report="demo")
    second = publish_data(files, store, report="demo")
    assert first.changed and not second.changed and second.unchanged == ["a.csv"]
    assert [v.id for v in store.versions(DATA_PUBLICATION)] == ["v1"]
    assert pull_data(store, tmp_path / "out").files == 1


def corrected_data(project, tmp_path):
    """Two data publications: b.csv as it was, then corrected."""
    run(project, "push", "--yes")
    (tmp_path / "data" / "b.csv").write_text("b,CORRECTED\n")
    seal_run(project, tmp_path)
    run(project, "push", "--yes")


def manifest_naming(tmp_path, folder, inputs):
    (tmp_path / folder).mkdir()
    (tmp_path / folder / "manifest.json").write_text(json.dumps({"inputs": {
        name: sha256_hex(data) for name, data in inputs.items()}}))
    return tmp_path / folder


def test_an_earlier_version_of_the_data_can_be_pulled_by_version_or_by_date(project, capsys, tmp_path):
    corrected_data(project, tmp_path)
    assert run(project, "pull", "--to", str(tmp_path / "now")) == 0
    assert (tmp_path / "now" / "b.csv").read_bytes() == b"b,CORRECTED\n"

    assert run(project, "pull", "--version", "v1", "--to", str(tmp_path / "then")) == 0
    assert (tmp_path / "then" / "b.csv").read_bytes() == b"b,2\n"
    published = json.loads((tmp_path / "then" / DATA_PUBLICATION).read_text())["published_at"]
    assert run(project, "pull", "--version", published, "--to", str(tmp_path / "by-date")) == 0
    assert (tmp_path / "by-date" / "b.csv").read_bytes() == b"b,2\n"
    capsys.readouterr()
    assert run(project, "pull", "--version", "1999", "--to", str(tmp_path / "none")) == 1
    assert "No publication has the version or date '1999'" in capsys.readouterr().err


def test_pulling_for_a_publication_finds_the_data_its_manifest_names(project, capsys, tmp_path):
    corrected_data(project, tmp_path)
    old = manifest_naming(tmp_path, "old-run", {"a.csv": b"a,1\n", "b.csv": b"b,2\n"})
    assert run(project, "pull", "--for-publication", str(old), "--to", str(tmp_path / "for-old")) == 0
    assert (tmp_path / "for-old" / "b.csv").read_bytes() == b"b,2\n"  # the version it was made from, not the head
    new = manifest_naming(tmp_path, "new-run", {"a.csv": b"a,1\n", "b.csv": b"b,CORRECTED\n"})
    assert run(project, "pull", "--for-publication", str(new), "--to", str(tmp_path / "for-new")) == 0
    assert (tmp_path / "for-new" / "b.csv").read_bytes() == b"b,CORRECTED\n"

    capsys.readouterr()
    other = manifest_naming(tmp_path, "other-run", {"a.csv": b"a,1\n", "b.csv": b"something else\n"})
    assert run(project, "pull", "--for-publication", str(other), "--to", str(tmp_path / "for-other")) == 1
    assert "No version of the published data matches" in capsys.readouterr().err
    assert not (tmp_path / "for-other").exists()
    assert run(project, "pull", "--for-publication", str(tmp_path / "data"), "--to", str(tmp_path / "x")) == 1
    assert "Not a pulled publication" in capsys.readouterr().err


def test_data_that_is_not_what_the_run_read_is_refused_and_nothing_is_written(project, capsys, tmp_path):
    (tmp_path / "data" / "b.csv").write_text("changed after the run\n")
    assert run(project, "push", "--yes") == 1
    assert "changed since the run read it: b.csv" in capsys.readouterr().err
    (tmp_path / "data" / "a.csv").unlink()
    assert run(project, "push", "--yes") == 1
    assert "missing: a.csv" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()


def test_the_data_of_another_run_can_be_published_from_its_exports(project, capsys, tmp_path):
    other = make_folder(tmp_path / "other-run", manifest_extra={"inputs": {"a.csv": sha256_hex(b"a,1\n")}})
    assert run(project, "push", "--yes", "--from", str(other)) == 0
    assert "Files:     1 " in capsys.readouterr().out
    assert not (tmp_path / "published" / "source-data" / "b.csv").exists()


def keeps_a_table(project):
    """Make the demo report name `data/input_sources.csv` as its table of where inputs came from."""
    config = project / "config" / "reports.toml"
    text = config.read_text()
    assert "input_root" in text
    config.write_text(text.replace("input_root", 'input_sources = "data/input_sources.csv"\ninput_root', 1))


def link_run(project, tmp_path, url="https://example.org/b.csv", with_table=False):
    """The exports of a run that read a.csv (stored) and b.csv (a link), as `input_sources` records them; with
    `with_table`, the run lists `data/input_sources.csv` among its inputs too, as runs now do."""
    names = ["a.csv", "b.csv", *(["data/input_sources.csv"] if with_table else [])]
    inputs = {name: sha256_hex((tmp_path / "data" / name).read_bytes()) for name in names}
    sources = {"a.csv": {"type": "stored"}, "b.csv": {"type": "link", "download_url": url}}
    make_folder(project / "exports" / "demo", manifest_extra={"inputs": inputs, "input_sources": sources})


def test_a_link_input_is_recorded_as_a_url_and_not_uploaded(project, capsys, tmp_path):
    link_run(project, tmp_path)
    assert run(project, "push", "--yes") == 0
    assert "Files:     2 (0.0 MB; 1 written, 0 unchanged; 1 link(s) recorded as URLs, not stored)" in capsys.readouterr().out
    published = tmp_path / "published" / "source-data"
    assert sorted(p.name for p in published.iterdir() if p.is_file()) == ["a.csv", DATA_PUBLICATION]
    files = {f["path"]: f for f in json.loads((published / DATA_PUBLICATION).read_text())["files"]}
    assert files["b.csv"] == {"path": "b.csv", "sha256": sha256_hex(b"b,2\n"), "size": 4, "url": "https://example.org/b.csv"}
    assert "id" in files["a.csv"] and "url" not in files["a.csv"]


def test_pushing_a_link_again_changes_nothing_and_a_dry_run_counts_it(project, capsys, tmp_path):
    link_run(project, tmp_path)
    assert run(project, "push", "--yes") == 0
    capsys.readouterr()
    assert run(project, "push", "--yes") == 0
    assert "0 written, 1 unchanged; 1 link(s)" in capsys.readouterr().out
    assert run(project, "push", "--dry-run") == 0
    assert "1 link(s) recorded as URLs, not stored" in capsys.readouterr().out


def test_a_link_without_an_https_url_is_refused_and_nothing_is_written(project, capsys, tmp_path):
    link_run(project, tmp_path, url="http://example.org/b.csv")
    assert run(project, "push", "--yes") == 1
    assert "b.csv is a link, so its download link must be an https:// URL" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()


def served(content):
    """An opener serving `content[url]` that records what was asked."""
    import io
    asked = []

    def open_it(url):
        asked.append(url)
        return io.BytesIO(content[url])
    open_it.asked = asked
    return open_it


def test_pull_downloads_a_link_checked_and_reads_the_rest_from_the_location(project, capsys, tmp_path, monkeypatch):
    from notebook_project import link_download
    link_run(project, tmp_path)
    assert run(project, "push", "--yes") == 0
    opener = served({"https://example.org/b.csv": b"b,2\n"})
    monkeypatch.setattr(link_download, "open_url", opener)
    capsys.readouterr()
    assert run(project, "pull", "--to", str(tmp_path / "pulled")) == 0
    assert (tmp_path / "pulled/a.csv").read_text() == "a,1\n" and (tmp_path / "pulled/b.csv").read_text() == "b,2\n"
    assert opener.asked == ["https://example.org/b.csv"]
    assert "downloading b.csv" in capsys.readouterr().err


def test_a_link_that_serves_other_bytes_leaves_nothing_behind(project, capsys, tmp_path, monkeypatch):
    from notebook_project import link_download
    link_run(project, tmp_path)
    assert run(project, "push", "--yes") == 0
    monkeypatch.setattr(link_download, "open_url", served({"https://example.org/b.csv": b"CHANGED"}))
    with pytest.raises(PublishError, match="Cannot pull; nothing was kept: b.csv: what https://example.org/b.csv serves now"):
        pull_data(LocalStorage(tmp_path / "published" / "source-data"), tmp_path / "pulled2")
    assert not (tmp_path / "pulled2").exists() and not list(tmp_path.glob(".pulled2-partial-*"))


def test_pulling_for_a_publication_finds_data_that_includes_a_link(project, capsys, tmp_path, monkeypatch):
    from notebook_project import link_download
    link_run(project, tmp_path)
    assert run(project, "push", "--yes") == 0
    monkeypatch.setattr(link_download, "open_url", served({"https://example.org/b.csv": b"b,2\n"}))
    assert run(project, "pull", "--for-publication", str(project / "exports" / "demo"), "--to", str(tmp_path / "pulled3")) == 0
    assert (tmp_path / "pulled3/b.csv").is_file()


def test_the_inputs_provenance_file_is_published_like_any_input_because_the_run_lists_it(project, capsys, tmp_path):
    (tmp_path / "data" / "data").mkdir()
    (tmp_path / "data" / "data" / "input_sources.csv").write_text("source_file,capture_basis,sha256\n")
    link_run(project, tmp_path, with_table=True)
    assert run(project, "push", "--yes") == 0
    assert (tmp_path / "published" / "source-data" / "data" / "input_sources.csv").is_file()


def test_a_run_that_did_not_list_the_table_as_an_input_is_not_pushed_when_the_report_names_one(project, capsys, tmp_path):
    keeps_a_table(project)
    (tmp_path / "data" / "data").mkdir()
    (tmp_path / "data" / "data" / "input_sources.csv").write_text("source_file,capture_basis,sha256\n")
    assert run(project, "push", "--yes") == 1  # the fixture's manifest is from before the table was recorded at all
    assert "does not list data/input_sources.csv among its inputs" in capsys.readouterr().err
    link_run(project, tmp_path)  # sealed after `input_sources` was recorded, but before the table was listed as an input
    assert run(project, "push", "--yes") == 1
    assert "does not list data/input_sources.csv among its inputs" in capsys.readouterr().err
    assert not (tmp_path / "published").exists()
