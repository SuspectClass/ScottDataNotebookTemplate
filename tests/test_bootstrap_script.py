"""The standalone script that reproduces a published run from nothing (`bootstrap_script`)."""

import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from civic_notebook_tools.storage import LocalStorage, publish
from civic_notebook_tools.storage.base import sha256_hex
from notebook_project.publishing import REPOSITORY
from civic_notebook_tools.storage.data import plan_data, publish_data
from tests.publication_helpers import make_folder

SCRIPT = Path(__file__).parent.parent / "scripts" / "bootstrap.py"
spec = importlib.util.spec_from_file_location("bootstrap_script", SCRIPT)
assert spec and spec.loader
bootstrap_script = importlib.util.module_from_spec(spec)
sys.modules["bootstrap_script"] = bootstrap_script
spec.loader.exec_module(bootstrap_script)  # it is a standalone script, not part of the package
main = bootstrap_script.main

POINTER = {"url": "gdrive:data-folder", "record_id": "data-publication.json", "download_url": bootstrap_script.DRIVE_URL}


def git(repo, *args):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo,
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


HELP = f"https://github.com/{REPOSITORY}/blob/main/README.md#a-folder-that-is-not-shared-publicly"


@pytest.fixture
def world(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[tool.poe.tasks]\nreproduce = "python -m notebook_project.commands reproduce"\n')
    (repo / "src" / "notebook_project").mkdir(parents=True)
    (repo / "src" / "notebook_project" / "labels.py").write_text("")  # code whose `poe reproduce` prints the closing lines itself
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "the code")
    commit = git(repo, "rev-parse", "HEAD")

    data = tmp_path / "data"
    data.mkdir()
    (data / "a.csv").write_text("a,1\n")
    data_store = LocalStorage(tmp_path / "data-location")
    publish_data(plan_data(data, [data / "a.csv"]), data_store, report="demo")

    folder = make_folder(tmp_path / "run", manifest_extra={"run_id": "20260101T000000Z-abc",
        
        "git": {"commit": commit, "clean": True}, "inputs": {"a.csv": sha256_hex(b"a,1\n")}})
    store = LocalStorage(tmp_path / "location")
    publish(folder, store, git_remote="https://example.invalid/elsewhere.git", data=POINTER)
    drive = {e.path: store.read(e.path) for e in store.entries()}
    drive.update({e.path: data_store.read(e.path) for e in data_store.entries()})  # ids are paths here
    return SimpleNamespace(repo=repo, commit=commit, drive=drive, tmp=tmp_path, store=store,
                           data_store=data_store, calls=[], envs=[], requested=[], tokens=[])


def run_script(world, *argv, tools=("git", "poetry", "pandoc"), drive=None, environment=None, private=None,
               reproduce_status=0, links=None):
    """`private` is the access token that unlocks the fake Drive's files; without it they are not shared.
    `links` maps an address outside Drive to its content (a missing one answers HTTP 404)."""
    drive = world.drive if drive is None else drive

    def opener(url, token):
        world.tokens.append(token)
        if url.startswith("https://links.example/"):
            world.requested.append(url)
            if url not in (links or {}):
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)  # type: ignore[arg-type]
            return io.BytesIO(links[url])
        file_id = re.search(r"[?&]id=([^&]+)|/files/([^?]+)", url)
        file_id = file_id.group(1) or file_id.group(2)
        world.requested.append(file_id)
        shared = private is None or (token == private and "googleapis" in url)
        if file_id not in drive or not shared:
            raise urllib.error.HTTPError(url, 403 if file_id in drive else 404, "no", None, None)  # type: ignore[arg-type]
        return io.BytesIO(drive[file_id])

    def run(command, cwd=None, env=None):
        world.calls.append(command)
        if env is not None:
            world.envs.append((command[:2], env))
        if command[0] == "git":
            return subprocess.run(command, cwd=cwd, capture_output=True, text=True)
        if command[:3] == ["poetry", "run", "poe"]:
            return subprocess.CompletedProcess(command, reproduce_status)
        return subprocess.CompletedProcess(command, 0)

    return main(["publication.json", *argv], repository=str(world.repo), opener=opener, run=run,
                which=lambda name: f"/bin/{name}" if name in tools else None, environment=environment or {})


def test_it_fetches_the_run_its_code_and_its_data_then_reruns_it(world, capsys):
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into)) == 0
    assert (into / "published" / "manifest.json").is_file() and (into / "published" / "publication.json").is_file()
    assert (into / "data" / "a.csv").read_bytes() == b"a,1\n"
    assert git(into / "code", "rev-parse", "HEAD") == world.commit
    assert ["poetry", "sync"] in world.calls
    assert world.calls[-1] == ["poetry", "run", "poe", "reproduce", str(into / "published")]
    assert "data-publication.json" in world.requested and "publication.json" in world.requested


def test_no_run_sets_everything_up_and_says_where_it_is(world, capsys):
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into), "--no-run") == 0
    assert ["poetry", "sync"] in world.calls and world.calls[-1] != ["poetry", "run", "poe", "reproduce", str(into / "published")]
    out = capsys.readouterr().out.rstrip()
    assert out.endswith("\n".join((f"Setup successful\nFolder:               {into.resolve()}",
                                    f"Code:                 {(into / 'code').resolve()}",
                                    f"Data:                 {(into / 'data').resolve()}",
                                    f"Exports (published):  {(into / 'published').resolve()}")))


def test_without_into_the_folder_is_named_from_the_run_and_sizes_are_shown(world, capsys, monkeypatch):
    here = world.tmp / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    manifest = json.loads(world.drive["manifest.json"])
    assert run_script(world, "--no-run") == 0
    folder = here / f"reproduce-{manifest['run_id']}"
    assert (folder / "published" / "manifest.json").is_file() and (folder / "data" / "a.csv").is_file()
    out = capsys.readouterr().out
    assert re.search(r"Downloading the input data \(1 files, 0\.0 MB\)", out)
    assert f"Folder:               {folder.resolve()}" in out


def test_a_folder_that_is_not_empty_or_missing_tools_stop_before_any_download(world, capsys):
    (world.tmp / "work").mkdir()
    (world.tmp / "work" / "keep.txt").write_text("mine")
    assert run_script(world, "--into", str(world.tmp / "work")) == 1
    assert "is not empty" in capsys.readouterr().err
    assert run_script(world, "--into", str(world.tmp / "new"), tools=("git",)) == 1
    err = capsys.readouterr().err
    assert "poetry: https://python-poetry.org" in err and "pandoc: https://pandoc.org" in err and "git:" not in err
    assert world.requested == [] and not (world.tmp / "new").exists()


def test_a_folder_that_needs_signing_in_says_so(world, capsys):
    assert run_script(world, "--into", str(world.tmp / "work"), drive={}) == 1
    err = capsys.readouterr().err
    assert "error: Can't read the published data: Google asked for a sign-in." in err and HELP in err
    assert not (world.tmp / "work" / "code").exists()


def test_a_private_data_folder_is_found_before_the_published_run_is_downloaded(world, capsys):
    drive = {name: content for name, content in world.drive.items() if name != "data-publication.json"}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    assert HELP in capsys.readouterr().err
    assert "tables/a.tsv" not in world.requested and not (world.tmp / "work" / "published").exists()


def test_a_download_that_is_not_the_published_file_is_refused_and_leaves_nothing(world, capsys):
    bad = {**world.drive, "tables/a.tsv": b"not what was published"}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=bad) == 1
    err = capsys.readouterr().err
    assert "is not the expected one. The server answered" in err and "bytes of" in err and "Google limits" not in err
    assert not list((world.tmp / "work").rglob("*.part")) and not (world.tmp / "work" / "published" / "tables" / "a.tsv").exists()


def test_data_that_was_corrected_since_the_run_is_reported_before_downloading_it(world, capsys):
    (world.tmp / "data" / "a.csv").write_text("a,CORRECTED\n")
    publish_data(plan_data(world.tmp / "data", [world.tmp / "data" / "a.csv"]), world.data_store, report="demo")
    drive = {**world.drive, "a.csv": b"a,CORRECTED\n",
             "data-publication.json": world.data_store.read("data-publication.json")}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    err = capsys.readouterr().err
    assert "corrected after this run was made (a.csv differ)" in err and "--for-publication" in err
    assert not (world.tmp / "work" / "data").exists() and ["poetry", "sync"] not in world.calls


def test_inputs_the_published_data_lacks_are_named_without_advice_to_sign_in(world, capsys):
    manifest = json.loads(world.drive["manifest.json"])
    manifest["inputs"]["derived/other.csv"] = "00"
    raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    publication = json.loads(world.drive["publication.json"])
    publication["manifest_sha256"] = sha256_hex(raw)
    next(f for f in publication["files"] if f["path"] == "manifest.json")["sha256"] = sha256_hex(raw)
    drive = {**world.drive, "manifest.json": raw, "publication.json": json.dumps(publication).encode()}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    err = capsys.readouterr().err
    assert "The published data is incomplete, this notebook can't be executed: it has no derived/other.csv." in err
    assert "sign in" not in err and "Google" not in err


def test_a_publication_that_does_not_name_its_data_cannot_be_fetched_whole(world, capsys):
    record = json.loads(world.drive["publication.json"])
    del record["data"]
    drive = {**world.drive, "publication.json": json.dumps(record).encode()}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    assert "does not say where its input data is" in capsys.readouterr().err


def test_an_unsafe_path_in_a_publication_is_refused(world, capsys):
    record = json.loads(world.drive["publication.json"])
    next(f for f in record["files"] if f["path"] != "manifest.json")["path"] = "../escape.txt"
    drive = {**world.drive, "publication.json": json.dumps(record).encode()}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    assert "unsafe path" in capsys.readouterr().err
    assert not (world.tmp / "escape.txt").exists()


def test_code_whose_reproduce_does_not_print_its_own_result_is_set_up_but_not_rerun(world, capsys):
    git(world.repo, "rm", "-q", "src/notebook_project/labels.py")
    git(world.repo, "commit", "-q", "-m", "before labelled output")
    manifest = json.loads(world.drive["manifest.json"])
    manifest["git"]["commit"] = git(world.repo, "rev-parse", "HEAD")
    raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    publication = json.loads(world.drive["publication.json"])
    publication["manifest_sha256"] = sha256_hex(raw)
    next(f for f in publication["files"] if f["path"] == "manifest.json")["sha256"] = sha256_hex(raw)
    drive = {**world.drive, "manifest.json": raw, "publication.json": json.dumps(publication).encode()}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 2
    assert "older than this script can rerun" in capsys.readouterr().err


def test_a_web_page_instead_of_a_file_is_taken_to_mean_it_is_not_shared(world, capsys):
    page = b"<html>Sign in to Google</html>"
    for name in ("publication.json", "data-publication.json"):
        assert run_script(world, "--into", str(world.tmp / name), drive={**world.drive, name: page}) == 1
        err = capsys.readouterr().err
        assert "Google asked for a sign-in" in err and HELP in err
        assert "Traceback" not in err


def test_a_private_folder_is_read_with_an_access_token(world, capsys):
    into = str(world.tmp / "work")
    assert run_script(world, "--into", into, private="tok") == 1  # not shared, and no token
    assert HELP in capsys.readouterr().err

    assert run_script(world, "--into", into, "--no-run", private="tok", environment={"GOOGLE_ACCESS_TOKEN": "tok"}) == 0
    assert (world.tmp / "work" / "data" / "a.csv").read_bytes() == b"a,1\n"
    assert set(world.tokens[1:]) == {"tok"}  # every download after the first failed attempt used it


def test_a_token_that_is_wrong_or_cannot_read_the_folder_says_so_without_advice_about_sharing(world, capsys):
    assert run_script(world, "--into", str(world.tmp / "work"), private="tok",
                      environment={"GOOGLE_ACCESS_TOKEN": "stale"}) == 1
    err = capsys.readouterr().err
    assert "cannot read file" in err and HELP not in err


def test_it_logs_the_rerun_and_returns_what_poe_reproduce_returned(world, capsys):
    assert run_script(world, "--into", str(world.tmp / "work")) == 0
    out = capsys.readouterr().out
    assert "Downloading the input data (1 files, 0.0 MB), done" in out and out.rstrip().endswith("Run log:")
    assert "Result:" not in out  # the code's own `poe reproduce` prints the result
    assert run_script(world, "--into", str(world.tmp / "again"), reproduce_status=1) == 1


def test_the_progress_bar_redraws_on_a_terminal_and_is_one_line_otherwise(capsys):
    Bar = bootstrap_script.Bar
    bar = Bar("Downloading", 200, tty=True)
    bar.advance(100)
    bar.advance(100)
    bar.finish()
    out = capsys.readouterr().out
    assert "[############............]  50%" in out and "[########################] 100%" in out and out.endswith("\n")

    quiet = Bar("Downloading", 200, tty=False)
    quiet.advance(200)
    quiet.finish()
    assert capsys.readouterr().out == "Downloading, done\n"


def test_poetry_keeps_its_environment_and_downloads_inside_the_folder_unless_told_otherwise(world):
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into)) == 0
    assert [command for command, _ in world.envs] == [["poetry", "sync"], ["poetry", "run"]]
    for _, env in world.envs:
        assert env["POETRY_VIRTUALENVS_IN_PROJECT"] == "true"
        assert env["POETRY_CACHE_DIR"] == str(into.resolve() / ".cache" / "poetry")
    world.envs.clear()
    assert run_script(world, "--into", str(world.tmp / "again"),
                      environment={"POETRY_CACHE_DIR": "/elsewhere", "POETRY_VIRTUALENVS_IN_PROJECT": "false"}) == 0
    assert all(env["POETRY_CACHE_DIR"] == "/elsewhere" and env["POETRY_VIRTUALENVS_IN_PROJECT"] == "false"
               for _, env in world.envs)


def test_files_a_drive_or_the_finder_adds_do_not_make_the_clone_look_modified(world):
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into), "--no-run") == 0
    for name in ("._.venv", ".DS_Store"):
        (into / "code" / name).write_text("x")
    assert git(into / "code", "status", "--porcelain") == ""


def test_a_publication_in_a_local_folder_is_reproduced_from_its_file_url_without_any_credentials(world, capsys):
    """Nothing is faked but the commands run: the real downloader reads `file://` URLs."""
    pointer = {**POINTER, "download_url": world.data_store.download_url("{id}")}
    publish(world.store.root / ".." / "run", world.store, git_remote="x", data=pointer)
    into = world.tmp / "work"

    def run(command, cwd=None, env=None):
        world.calls.append(command)
        if command[0] == "git":
            return subprocess.run(command, cwd=cwd, capture_output=True, text=True)
        return subprocess.CompletedProcess(command, 0)

    reference = world.store.reference("publication.json")
    assert reference.startswith("file:///") and reference.endswith("/location/publication.json")
    assert main([reference, "--into", str(into), "--no-run"], repository=str(world.repo), run=run,
                which=lambda name: f"/bin/{name}", environment={}) == 0
    assert (into / "published" / "manifest.json").is_file()
    assert (into / "data" / "a.csv").read_bytes() == b"a,1\n"
    assert git(into / "code", "rev-parse", "HEAD") == world.commit


def test_the_code_is_always_cloned_from_this_repository_whatever_the_publication_says(world):
    cloned = []

    def run(command, cwd=None, env=None):
        if command[:2] == ["git", "clone"]:
            cloned.append(command[-2])
        return subprocess.run(["git", "--version"], capture_output=True, text=True)

    run_script_args = ["publication.json", "--into", str(world.tmp / "work"), "--no-run"]
    assert json.loads(world.drive["publication.json"])["git_remote"] == "https://example.invalid/elsewhere.git"
    main(run_script_args, opener=lambda url, token: io.BytesIO(world.drive[re.search(r"id=([^&]+)", url).group(1)]),
         run=run, which=lambda name: f"/bin/{name}", environment={})
    assert cloned == [bootstrap_script.REPOSITORY] == [f"https://github.com/{REPOSITORY}.git"]


def test_a_publication_in_a_format_this_script_does_not_read_is_refused(world, capsys):
    record = {**json.loads(world.drive["publication.json"]), "schema": 2}
    drive = {**world.drive, "publication.json": json.dumps(record).encode()}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    assert "schema 2" in capsys.readouterr().err and not (world.tmp / "work" / "published").exists()


def test_a_publication_whose_data_has_no_download_address_says_what_to_do(world, capsys):
    record = json.loads(world.drive["publication.json"])
    del record["data"]["download_url"]
    drive = {**world.drive, "publication.json": json.dumps(record).encode()}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    assert "does not say where to download its input data from" in capsys.readouterr().err


def test_the_script_and_the_tool_agree_about_where_the_code_lives():
    from civic_notebook_tools.storage.publication import SCHEMA

    assert bootstrap_script.REPOSITORY == f"https://github.com/{REPOSITORY}.git"
    assert bootstrap_script.SCHEMA == SCHEMA


# -- scripts/bootstrap.sh: the stub that checks Python and fetches the script at a ref ------------------------------

STUB = SCRIPT.with_name("bootstrap.sh")


def run_stub(tmp_path, *argv, python=True, download=True, shell="sh"):
    """The stub with fake `curl` (which copies a stand-in script) and, optionally, no python3 at all."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "curl").write_text("#!/bin/sh\n"
                                  'echo "$@" >> "$FAKE_LOG"\n'
                                  f'{"" if download else "exit 22"}\n'
                                  'while [ "$#" -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
                                  'printf "import sys; print(\'ran with\', sys.argv[1:])" > "$out"\n')
    (bin_dir / "curl").chmod(0o755)
    for tool in ("sh", "mktemp", "rm", "dirname", "cat"):
        link = bin_dir / tool
        if not link.exists():
            link.symlink_to(subprocess.run(["which", shell if tool == "sh" else tool], capture_output=True, text=True).stdout.strip())
    if python:
        link = bin_dir / "python3"
        if not link.exists():
            link.symlink_to(sys.executable)
    log = tmp_path / "curl.log"
    return subprocess.run([str(bin_dir / "sh"), str(STUB), *argv], capture_output=True, text=True,
                          env={"PATH": str(bin_dir), "FAKE_LOG": str(log)}, stdin=subprocess.DEVNULL,
                          start_new_session=True), log  # no controlling terminal, as under cron or CI


def test_the_stub_fetches_the_script_at_the_given_ref_and_runs_it_with_the_rest(tmp_path):
    done, log = run_stub(tmp_path, "reproduce-v1", "1AbC", "--no-run")
    assert done.returncode == 0, done.stderr
    assert "ran with ['1AbC', '--no-run']" in done.stdout
    assert (f"https://raw.githubusercontent.com/{REPOSITORY}/reproduce-v1/scripts/bootstrap.py"
            in log.read_text())


@pytest.mark.skipif(shutil.which("dash") is None, reason="dash is not installed")
def test_the_stub_runs_under_dash_without_a_terminal(tmp_path):
    done, _ = run_stub(tmp_path, "reproduce-v1", "1AbC", "--no-run", shell="dash")
    assert done.returncode == 0 and "ran with ['1AbC', '--no-run']" in done.stdout, done.stderr


def test_the_stub_without_python_points_to_the_instructions_instead_of_failing_obscurely(tmp_path):
    done, log = run_stub(tmp_path, "reproduce-v1", "1AbC", python=False)
    assert done.returncode == 1 and not log.exists()
    assert "Python 3.9 or newer is needed" in done.stderr and "README.md#prerequisites" in done.stderr


def test_the_stub_says_which_address_it_could_not_download(tmp_path):
    done, _ = run_stub(tmp_path, "nonesuch", "1AbC", download=False)
    assert done.returncode == 1
    assert f"could not download https://raw.githubusercontent.com/{REPOSITORY}/nonesuch/scripts/bootstrap.py" in done.stderr


def test_the_stub_needs_a_ref_and_a_publication(tmp_path):
    done, _ = run_stub(tmp_path, "reproduce-v1")
    assert done.returncode == 2 and "usage:" in done.stderr


def test_an_address_that_was_only_reserved_says_nothing_has_been_published(world, capsys):
    drive = {**world.drive, "publication.json": b'{"schema": 1, "reserved": true}\n'}
    assert run_script(world, "--into", str(world.tmp / "work"), drive=drive) == 1
    assert "Nothing has been published at that address yet" in capsys.readouterr().err
    assert not (world.tmp / "work" / "published").exists()


def test_the_input_files_go_where_the_report_reads_them_measured_from_the_clone(tmp_path):
    code = tmp_path / "work" / "code"
    folder = bootstrap_script.data_folder
    assert folder({"report_contract": {"input_root": "../data"}}, code) == tmp_path / "work" / "data"
    assert folder({"report_contract": {"input_root": "examples/data"}}, code) == code / "examples" / "data"
    assert folder({}, code) == tmp_path / "work" / "data"  # a manifest that does not say: the usual place
    with pytest.raises(bootstrap_script.Failure, match="outside the folder"):
        folder({"report_contract": {"input_root": "../../elsewhere"}}, code)


# -- linked inputs, and the table of where each input came from ------------------------------------

LINK = "https://links.example/big.parquet"


def with_link(world, content=b"big,2\n", published_as=None, sources=True):
    """The fixture's data publication, republished with one more input that is a link (not stored in Drive), and
    optionally `data/input_sources.csv`; the run's manifest lists both big.parquet and a.csv as its inputs."""
    data = world.tmp / "data2"
    data.mkdir()
    (data / "a.csv").write_text("a,1\n")
    (data / "big.parquet").write_bytes(content)
    files = [data / "a.csv", data / "big.parquet"]
    if sources:
        (data / "data").mkdir()
        (data / "data" / "input_sources.csv").write_text("source_file,capture_basis,sha256\n")
        files.append(data / "data" / "input_sources.csv")
    store = LocalStorage(world.tmp / "data-location2")
    publish_data(plan_data(data, files, {"big.parquet": published_as or LINK}), store, report="demo")
    manifest = json.loads(world.drive["manifest.json"])
    manifest["inputs"] = {"a.csv": sha256_hex(b"a,1\n"), "big.parquet": sha256_hex(content),
                          **({"data/input_sources.csv": sha256_hex(b"source_file,capture_basis,sha256\n")} if sources else {})}
    raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    publication = json.loads(world.drive["publication.json"])
    publication["manifest_sha256"] = sha256_hex(raw)
    next(f for f in publication["files"] if f["path"] == "manifest.json")["sha256"] = sha256_hex(raw)
    drive = {**world.drive, "manifest.json": raw, "publication.json": json.dumps(publication).encode()}
    drive.update({e.path: store.read(e.path) for e in store.entries()})
    return drive


def test_an_input_published_as_a_link_is_downloaded_from_its_address_and_checked(world):
    drive = with_link(world)
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into), "--no-run", drive=drive, links={LINK: b"big,2\n"}) == 0
    assert (into / "data" / "big.parquet").read_bytes() == b"big,2\n" and (into / "data" / "a.csv").is_file()
    assert LINK in world.requested


def test_a_link_that_no_longer_answers_names_the_file_and_the_error_without_advice_about_signing_in(world, capsys):
    drive = with_link(world)
    assert run_script(world, "--into", str(world.tmp / "work"), "--no-run", drive=drive, links={}) == 1
    err = capsys.readouterr().err
    assert f"Downloading {LINK} failed: HTTP 404 Not Found" in err and "sign-in" not in err and "shared publicly" not in err


def test_a_link_whose_file_has_changed_is_refused_and_nothing_is_kept(world, capsys):
    drive = with_link(world)
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into), "--no-run", drive=drive, links={LINK: b"other\n"}) == 1
    assert "is not the expected one" in capsys.readouterr().err
    assert not (into / "data" / "big.parquet").exists() and not (into / "data" / "big.parquet.part").exists()


def test_the_table_of_where_inputs_came_from_is_fetched_like_any_input_because_the_manifest_lists_it(world):
    drive = with_link(world)
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into), "--no-run", drive=drive, links={LINK: b"big,2\n"}) == 0
    assert (into / "data" / "data" / "input_sources.csv").read_text() == "source_file,capture_basis,sha256\n"


def test_runs_that_predate_the_table_are_fetched_without_it(world):
    drive = with_link(world, sources=False)
    into = world.tmp / "work"
    assert run_script(world, "--into", str(into), "--no-run", drive=drive, links={LINK: b"big,2\n"}) == 0
    assert not (into / "data" / "data" / "input_sources.csv").exists()


def test_an_input_root_that_is_the_folder_beside_the_clone_puts_the_files_there(tmp_path):
    code = tmp_path / "work" / "code"
    assert bootstrap_script.data_folder({"report_contract": {"input_root": ".."}}, code) == tmp_path / "work"


def test_a_link_that_is_not_https_is_refused_without_being_opened(world, capsys):
    drive = with_link(world)
    record = json.loads(drive["data-publication.json"])
    next(f for f in record["files"] if f["path"] == "big.parquet")["url"] = "file:///etc/hosts"
    drive["data-publication.json"] = json.dumps(record).encode()
    assert run_script(world, "--into", str(world.tmp / "work"), "--no-run", drive=drive) == 1
    assert "not an https:// address" in capsys.readouterr().err and "file:///etc/hosts" not in world.requested
