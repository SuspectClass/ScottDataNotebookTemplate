"""What a publisher is told about whether the line that reproduces a run from nothing will work for others."""

import io
import subprocess
import urllib.error
from email.message import Message

from notebook_project.storage.cli import reproduce_warnings
from notebook_project.storage.preflight import (commit_not_pushed, data_differences, head_commit, not_readable_anonymously,
                                     script_not_fetchable)


def git(cwd, *args):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True)
    return done.stdout.strip()


def test_a_commit_is_pushed_once_a_remote_branch_contains_it(tmp_path):
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    (clone / "a.txt").write_text("a")
    git(clone, "add", ".")
    git(clone, "commit", "-q", "-m", "one")
    commit = git(clone, "rev-parse", "HEAD")
    assert "is not on a remote branch you have fetched" in commit_not_pushed(clone, commit)
    git(clone, "push", "-q", "origin", "HEAD")
    assert commit_not_pushed(clone, commit) is None
    assert commit_not_pushed(clone, "") is None  # no commit named: nothing to say


def test_inputs_the_published_data_lacks_or_holds_in_another_version_are_named():
    record = {"files": [{"path": "a.csv", "sha256": "1"}, {"path": "b.csv", "sha256": "2"}]}
    assert data_differences({"a.csv": "1", "b.csv": "2"}, record) == []
    assert data_differences({"a.csv": "1", "b.csv": "9", "c.csv": "3"}, record) == [
        "the published data has no c.csv", "the published data holds another version of b.csv"]


class Page(io.BytesIO):
    def __init__(self, body, kind):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = kind


def test_a_file_that_comes_back_as_a_web_page_or_an_error_is_not_readable_anonymously():
    answers = {"https://x/file": Page(b"data", "application/octet-stream"),
               "https://x/page": Page(b"<html>sign in</html>", "text/html"),
               "https://x/hidden": urllib.error.HTTPError("https://x/hidden", 404, "no", None, None),  # type: ignore[arg-type]
               "https://x/down": urllib.error.URLError("no route")}

    def opener(request):
        answer = answers[request.full_url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    notes = not_readable_anonymously({"The script": "https://x/file", "The data": "https://x/page",
                                      "The record": "https://x/hidden", "The run": "https://x/down"}, opener)
    assert notes == ["The data cannot be fetched without a Google sign-in",
                     "The record cannot be fetched without a Google sign-in (HTTP 404)",
                     "The run could not be checked (no connection?)"]


def test_the_warnings_for_a_run_say_which_of_its_inputs_the_published_data_lacks(tmp_path):
    from civic_notebook_tools.provenance.run_manifest import MANIFEST_FILE
    from notebook_project.storage import LocalStorage
    from notebook_project.storage.data import DATA_PUBLICATION
    from notebook_project.storage.locations import Location

    (tmp_path / MANIFEST_FILE).write_text('{"git": {"commit": ""}, "inputs": {"a.csv": "1", "b.csv": "2"}}')
    store = LocalStorage(tmp_path / "data")
    store.write(DATA_PUBLICATION, b'{"files": [{"path": "a.csv", "sha256": "1"}]}')
    notes = reproduce_warnings(tmp_path, "", (Location(url="x"), store, store.stat(DATA_PUBLICATION)),
                               tmp_path, opener=lambda request: Page(b"ok", "text/plain"))
    assert notes == ["The published data has no b.csv"]


def test_the_script_is_fetchable_when_github_serves_it_and_the_reason_is_given_when_it_does_not():
    assert script_not_fetchable("https://x/s", lambda request: Page(b"#!/bin/sh", "text/plain")) is None

    def missing(request):
        raise urllib.error.HTTPError(request.full_url, 404, "no", Message(), None)

    def offline(request):
        raise urllib.error.URLError("down")

    assert script_not_fetchable("https://x/s", missing) == (
        "the script cannot be fetched from GitHub (HTTP 404); the repository must be public and the commit pushed")
    assert script_not_fetchable("https://x/s", offline) == "the script could not be checked (no connection?)"


def test_the_head_commit_is_the_checked_out_one_and_none_outside_a_repository(tmp_path):
    assert head_commit(tmp_path) is None
    repo = tmp_path / "repo"
    repo.mkdir()
    for command in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *command], cwd=repo, check=True)
    assert head_commit(repo) == subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                                               text=True).stdout.strip()


def test_the_warnings_for_a_run_with_inputs_but_no_published_data_say_so(tmp_path):
    from civic_notebook_tools.provenance.run_manifest import MANIFEST_FILE

    ok = lambda request: Page(b"ok", "text/plain")  # noqa: E731
    (tmp_path / MANIFEST_FILE).write_text('{"git": {"commit": ""}, "inputs": {"a.csv": "1"}}')
    notes = reproduce_warnings(tmp_path, "", None, tmp_path, opener=ok)
    assert len(notes) == 1 and notes[0].startswith("The run read input files but no data is published")
    (tmp_path / MANIFEST_FILE).write_text('{"git": {"commit": ""}, "inputs": {}}')
    assert reproduce_warnings(tmp_path, "", None, tmp_path, opener=ok) == []
