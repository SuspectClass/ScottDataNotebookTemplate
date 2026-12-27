"""Reproduce a published run from nothing: fetch it, the code it was made from, and its data, then rerun it.

This file is standalone (Python standard library only), because it runs before anything of this
project is installed. It is run through `scripts/bootstrap.sh`, which checks Python is there, fetches
this file at the tag or commit it is given, and passes on the rest. A push prints the whole line:

    curl -fsSL 'https://raw.githubusercontent.com/SuspectClass/ScottDataNotebookTemplate/<ref>/scripts/bootstrap.sh' | sh -s -- <ref> '<publication>'
    ... | sh -s -- <ref> '<publication>' --into ~/reproduce-check --no-run

Everything goes in one new folder, by default `./reproduce-<run id>` in the folder it is run from.

<publication> says where the published run is: the Drive id of its `publication.json`, or the URL of the file
(`file:///folder/publication.json` for a folder on this computer, a shared drive or a USB stick). Its other files
are found beside it by the paths in `publication.json`.

A Google Drive folder that is not shared publicly can be read with an access token for a Google account that can
read it (`poe gdrive-token` prints one): put it in GOOGLE_ACCESS_TOKEN.

It downloads the publication (every file checked against the sha256 in `publication.json`), clones this repository
at the commit the run's manifest names, installs from that commit's lockfile, downloads the input files the
manifest lists (each checked against the manifest's hash), and runs `poetry run poe reproduce`, which reruns the
report and compares the outputs with the published ones.
"""

# IF YOU CHANGE THIS FILE OR bootstrap.sh: published guides name this script by tag (reproduce-v1; see
# GUIDE_REPRODUCE_REF in notebooks/example_report.py). Make the next tag (reproduce-v2), point the constant at it,
# and do not move a tag a published guide uses. Readers of old guides keep the script they were published with.

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

# The only place code is cloned from. A project made from the template sets this and the same name in
# scripts/bootstrap.sh and src/notebook_project/storage/bootstrap.py to its own repository.
REPOSITORY = "https://github.com/SuspectClass/ScottDataNotebookTemplate.git"
SCHEMA = 1  # the publication.json this script understands
DRIVE_URL = "https://drive.usercontent.google.com/download?id={id}&export=download&confirm=t"  # no sign-in
API_URL = "https://www.googleapis.com/drive/v3/files/{id}?alt=media&supportsAllDrives=true"  # with a token
SIGN_IN = "Can't read the published data: Google asked for a sign-in."
HELP_URL = "https://github.com/SuspectClass/ScottDataNotebookTemplate/blob/main/README.md#a-folder-that-is-not-shared-publicly"
TOKEN_VARIABLE = "GOOGLE_ACCESS_TOKEN"

TOOLS = {
    "git": "https://git-scm.com/downloads",
    "poetry": "https://python-poetry.org/docs/#installation",
    "pandoc": "https://pandoc.org/installing.html",
}
CHUNK = 1 << 20

Opener = Callable[[str, "str | None"], BinaryIO]  # url, access token


class Failure(Exception):
    """Something to tell the person, and stop."""


class NotPublic(Failure):
    """A file cannot be downloaded without signing in."""


def open_url(url: str, token: str | None = None) -> BinaryIO:
    headers = {"User-Agent": "notebook-project-bootstrap", **({"Authorization": f"Bearer {token}"} if token else {})}
    request = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(request, timeout=60)  # type: ignore[no-any-return]


def http_reply(status: int | None, reason: object) -> str:
    """"HTTP 404 Not Found": what the server answered, as far as it said."""
    return " ".join(str(part) for part in ("HTTP", status, reason) if part) if status else "no HTTP status"


def lines(*rows: tuple[str, str | Path | None]) -> str:
    """`Label: value` lines, aligned, folders absolute (the same closing lines as the repository's own commands)."""
    shown = [(label + ":", str(value.resolve()) if isinstance(value, Path) else value)
             for label, value in rows if value is not None]
    width = max(len(label) for label, _ in shown)
    return "\n".join(f"{label.ljust(width)}  {value}" for label, value in shown)


def megabytes(size: int) -> str:
    return f"{size / 1_000_000:,.1f} MB"


def safe_path(path: str) -> str:
    parts = path.split("/")
    if not path or path.startswith("/") or "\\" in path or any(part in ("", ".", "..") for part in parts):
        raise Failure(f"The publication names an unsafe path: {path!r}")
    return path


@dataclass(frozen=True)
class Source:
    """Where files are downloaded from: `url` with `{id}` replaced by the file's id (a Drive id, or a path beside
    the publication). Google Drive is read through its API when there is an access token."""

    url: str
    opener: Opener = open_url
    token: str | None = None

    def download(self, file_id: str, destination: Path | None, sha256: str | None,
                 on_bytes: Callable[[int], None] | None = None) -> bytes:
        """Download a file. It goes to `destination` (nothing is kept in memory but its hash and, if there is no
        destination, its content), and is checked against `sha256` when given. `on_bytes` hears each chunk's size."""
        hasher, kept, size = hashlib.sha256(), [], 0
        url = self.url.replace("{id}", urllib.parse.quote(file_id))
        part = destination.with_name(destination.name + ".part") if destination else None
        try:
            with self.opener(url, self.token) as source:
                reply = http_reply(getattr(source, "status", None), getattr(source, "reason", None))
                kind = getattr(source, "headers", {}).get("Content-Type", "an unstated type")
                if part:
                    part.parent.mkdir(parents=True, exist_ok=True)
                out = part.open("wb") if part else None
                try:
                    while chunk := source.read(CHUNK):
                        hasher.update(chunk)
                        size += len(chunk)
                        if on_bytes:
                            on_bytes(len(chunk))
                        if out:
                            out.write(chunk)
                        else:
                            kept.append(chunk)
                finally:
                    if out:
                        out.close()
        except urllib.error.HTTPError as error:
            if part:
                part.unlink(missing_ok=True)
            raise self.refused(file_id, error.code, http_reply(error.code, error.reason)) from error
        except OSError as error:
            if part:
                part.unlink(missing_ok=True)
            raise Failure(f"Downloading file {file_id} failed: {error}") from error
        if sha256 is not None and hasher.hexdigest() != sha256:
            if part:
                part.unlink(missing_ok=True)
            raise Failure(f"The file from {url} is not the expected one. The server answered {reply} and sent "
                          f"{size:,} bytes of {kind} with sha256 {hasher.hexdigest()[:12]}; expected {sha256[:12]}.")
        if part and destination:
            part.replace(destination)
        return b"".join(kept)

    def refused(self, file_id: str, code: int, reply: str) -> Failure:
        if self.token and code == 401:
            return Failure(f"Google did not accept the access token in {TOKEN_VARIABLE} ({reply}; they last an hour); "
                           "get a new one.")
        if self.token and code in (403, 404):
            return Failure(f"The Google account that token is for cannot read file {file_id} ({reply}).")
        if code in (401, 403, 404):
            return NotPublic(f"{SIGN_IN} ({reply} for file {file_id})")
        return Failure(f"Downloading file {file_id} failed: {reply}")


class LinkSource(Source):
    """A linked input: one file at its publisher's own `https` address, fetched without any sign-in."""

    def refused(self, file_id: str, code: int, reply: str) -> Failure:
        return Failure(f"Downloading {file_id} failed: {reply}")


class Bar:
    """A progress bar for a stage that downloads `total` bytes: redrawn on a terminal when the percentage moves,
    and a single line when output is not a terminal (a log)."""

    WIDTH = 24

    def __init__(self, label: str, total: int, *, tty: bool | None = None):
        self.label, self.total, self.done, self.shown = label, max(total, 1), 0, -1
        self.tty = sys.stdout.isatty() if tty is None else tty

    def advance(self, size: int) -> None:
        self.done += size
        percent = min(100, self.done * 100 // self.total)
        if self.tty and percent != self.shown:
            self.shown = percent
            filled = percent * self.WIDTH // 100
            print(f"\r{self.label} [{'#' * filled}{'.' * (self.WIDTH - filled)}] {percent:3d}%", end="", flush=True)

    def finish(self) -> None:
        print(("\r" if self.tty else "") + f"{self.label}, done" + (" " * 30 if self.tty else ""))


def parse_json(data: bytes, file_id: str) -> Any:
    """A small file's JSON. Google answers a file that is not shared with a web page, not an error, so a reply
    that is not JSON is taken to mean the file cannot be read."""
    try:
        return json.loads(data)
    except ValueError as error:
        raise NotPublic(SIGN_IN) from error


def not_public_help() -> str:
    return f"How to read a folder that is not shared publicly: {HELP_URL}"


def check_tools(which: Callable[[str], str | None] = shutil.which) -> None:
    missing = [name for name in TOOLS if which(name) is None]
    if missing:
        raise Failure("These need to be installed first:\n" + "\n".join(f"  {name}: {TOOLS[name]}" for name in missing))


def pull_publication(publication: dict[str, Any], destination: Path, *, publication_bytes: bytes,
                     source: Source) -> dict[str, Any]:
    """The published files, each checked against `publication.json`, in `destination`; returns the run's manifest."""
    files = publication["files"]
    total = sum(f["size"] for f in files)
    bar = Bar(f"Downloading the published run ({len(files)} files, {megabytes(total)})", total)
    for record in files:
        source.download(record["id"], destination / safe_path(record["path"]), record["sha256"], bar.advance)
    bar.finish()
    (destination / "publication.json").write_bytes(publication_bytes)
    manifest_file = destination / "manifest.json"
    if not manifest_file.is_file():
        raise Failure("The publication does not include manifest.json")
    if hashlib.sha256(manifest_file.read_bytes()).hexdigest() != publication["manifest_sha256"]:
        raise Failure("manifest.json is not the one the publication describes")
    manifest: dict[str, Any] = json.loads(manifest_file.read_text(encoding="utf-8"))
    return manifest


def check_data(publication: dict[str, Any], source: Source, token: str | None, opener: Opener
               ) -> tuple[dict[str, Any], dict[str, dict[str, Any]], Source]:
    """Before anything large is downloaded: read the run's manifest and the data record (both small), and check
    that the published data has every input the run used, unchanged. Returns the manifest, the published
    data's files by path, and where the data is downloaded from."""
    pointer = publication.get("data")
    if not pointer:
        raise Failure("This publication does not say where its input data is, so it cannot be fetched here. "
                      "Put the run's input files in a `data` folder and run `poetry run poe reproduce` yourself.")
    entry = next((f for f in publication["files"] if f["path"] == "manifest.json"), None)
    if entry is None:
        raise Failure("The publication does not include manifest.json")
    manifest_bytes = source.download(entry["id"], None, entry["sha256"])
    if hashlib.sha256(manifest_bytes).hexdigest() != publication["manifest_sha256"]:
        raise Failure("manifest.json is not the one the publication describes")
    manifest: dict[str, Any] = parse_json(manifest_bytes, entry["id"])
    inputs: dict[str, str] = manifest["inputs"]
    where = data_source(pointer, token, opener)
    record = parse_json(where.download(pointer["record_id"], None, None), pointer["record_id"])
    held = {f["path"]: f for f in record["files"]}
    if missing := sorted(name for name in inputs if name not in held):
        raise Failure(f"The published data is incomplete, this notebook can't be executed: it has no {listed(missing)}.")
    if differ := sorted(name for name, digest in inputs.items() if held[name].get("sha256") != digest):
        raise Failure(f"The published data was corrected after this run was made ({listed(differ)} differ). "
                      "`poetry run poe data pull --for-publication` fetches the earlier version if you sign in "
                      "to Google.")
    return manifest, held, where


def pull_data(inputs: dict[str, str], held: dict[str, dict[str, Any]], destination: Path, *, source: Source) -> None:
    """The input files, each checked against the manifest's sha256, in `destination`. A file the data publication
    records as a link (it has a `url`, not a Drive `id`) is downloaded from that address."""
    total = sum(held[name]["size"] for name in inputs)
    bar = Bar(f"Downloading the input data ({len(inputs)} files, {megabytes(total)})", total)
    for name, digest in sorted(inputs.items()):
        record = held[name]
        if "id" in record:
            source.download(record["id"], destination / safe_path(name), digest, bar.advance)
        elif record.get("url"):
            if not record["url"].startswith("https://"):
                raise Failure(f"The link for {name} is not an https:// address: {record['url']}")
            LinkSource(record["url"], source.opener).download(
                record["url"], destination / safe_path(name), digest, bar.advance)
        else:
            raise Failure(f"The published data has neither a file nor a link for {name}")
    bar.finish()


def listed(names: list[str]) -> str:
    return ", ".join(names[:6]) + (f" (+{len(names) - 6} more)" if len(names) > 6 else "")


def clone_at(remote: str, commit: str, code_dir: Path, run: Callable[..., Any]) -> None:
    """Clone `remote` (always this project's repository, whatever the publication says) and check out `commit`."""
    print(f"Cloning {remote} at {commit[:8]}")
    if run(["git", "clone", "--quiet", remote, str(code_dir)]).returncode:
        raise Failure(f"Could not clone {remote}. If it is a private repository, clone it yourself and check out "
                      f"{commit}.")
    if run(["git", "checkout", "--quiet", "--detach", commit], cwd=code_dir).returncode:
        raise Failure(f"The repository does not have commit {commit}.")
    # Not part of the code: macOS writes `._name` companions of files on a FAT or exFAT drive (`._.venv`), which
    # would make the clone look modified, and `poe reproduce` refuses to rerun from a modified tree.
    exclude = code_dir / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a", encoding="utf-8") as stream:
        stream.write("\n._*\n.DS_Store\n.cache/\n")


def data_folder(manifest: Mapping[str, Any], code: Path) -> Path:
    """Where the run's input files go: the report's `input_root`, measured from the clone as the project measures it
    (`../data` is the folder beside the clone). A folder of the repository itself holds the same files already."""
    root = str((manifest.get("report_contract") or {}).get("input_root") or "../data")
    folder = Path(os.path.normpath(code / root))
    if not folder.is_relative_to(code.parent):
        raise Failure(f"The report reads its inputs from {root}, which is outside the folder this sets up")
    return folder


def tool_environment(into: Path, environment: Mapping[str, str]) -> dict[str, str]:
    """The environment for poetry: its virtualenv and downloads go under `into`, so the folder holds everything
    it made (and a full home disk, or a folder on another drive, does not matter). Settings already made win."""
    return {"POETRY_VIRTUALENVS_IN_PROJECT": "true", "POETRY_CACHE_DIR": str(into / ".cache" / "poetry"),
            **environment}


def publication_source(reference: str, token: str | None, opener: Opener) -> tuple[Source, str]:
    """Where the publication's files are and the id of its `publication.json` there. `reference` is a Drive id, or
    the URL of the `publication.json` (the files are beside it)."""
    if "://" not in reference:
        return Source(API_URL if token else DRIVE_URL, opener, token), reference
    folder, _, name = reference.rpartition("/")
    if not name:
        raise Failure(f"{reference} does not name a file; it should end with publication.json")
    return Source(folder + "/{id}", opener), name


def data_source(pointer: Mapping[str, Any], token: str | None, opener: Opener) -> Source:
    """Where the input data is, from the publication's pointer to it."""
    template = pointer.get("download_url")
    if not template:
        raise Failure("This publication does not say where to download its input data from (it was published "
                      "by an older version of the tool). Put the run's input files in a `data` folder and run "
                      "`poetry run poe reproduce` yourself.")
    return Source(API_URL if token and template == DRIVE_URL else template, opener, token if template == DRIVE_URL else None)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="bootstrap.sh", description=__doc__,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    root.add_argument("publication", help="The Drive id of publication.json, or the URL of the file")
    root.add_argument("--into", type=Path, default=None,
                      help="A new or empty folder to set everything up in (default: ./reproduce-<run id>, "
                           "named from the published run)")
    root.add_argument("--no-run", action="store_true", help="Set everything up but do not rerun the report")
    return root


def check_empty(into: Path) -> None:
    if into.exists() and (not into.is_dir() or any(into.iterdir())):
        raise Failure(f"{into} exists and is not empty; choose another folder with --into")


def main(argv: list[str] | None = None, *, repository: str = REPOSITORY, opener: Opener = open_url,
         run: Callable[..., Any] = subprocess.run,
         which: Callable[[str], str | None] = shutil.which, environment: Mapping[str, str] = os.environ) -> int:
    args = parser().parse_args(argv)
    into = args.into.expanduser().resolve() if args.into else Path()
    try:
        check_tools(which)
        if args.into:
            check_empty(into)
        token = environment.get(TOKEN_VARIABLE) or None
        source, publication_id = publication_source(args.publication, token, opener)
        publication_bytes = source.download(publication_id, None, None)
        publication = parse_json(publication_bytes, publication_id)
        if publication.get("reserved"):
            raise Failure("Nothing has been published at that address yet: it was reserved for a publication.")
        if publication.get("schema") != SCHEMA:
            raise Failure(f"This publication is in a format (schema {publication.get('schema')!r}) this script does "
                          f"not read; it understands schema {SCHEMA}. Use the script from the same release as the publication.")
        manifest, held, data_from = check_data(publication, source, token, opener)
        inputs = manifest["inputs"]
        if not args.into:
            into = Path(f"reproduce-{manifest.get('run_id', 'run')}").resolve()
        check_empty(into)
        published, code = into / "published", into / "code"
        manifest = pull_publication(publication, published, publication_bytes=publication_bytes, source=source)
        clone_at(repository, manifest["git"]["commit"], code, run)
        data = data_folder(manifest, code)  # after the clone: it may be a folder of the repository itself
        pull_data(inputs, held, data, source=data_from)
        print("Installing the run's locked environment (poetry sync)")
        if run(["poetry", "sync"], cwd=code, env=tool_environment(into, environment)).returncode:
            raise Failure("poetry sync failed; see its output above.")
    except NotPublic as error:
        print(f"error: {error}\n{not_public_help()}", file=sys.stderr)
        return 1
    except Failure as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    command = ["poetry", "run", "poe", "reproduce", str(published)]
    setup = (("Folder", into), ("Code", code), ("Data", data), ("Exports (published)", published))
    if args.no_run:
        print("\nSetup successful")
        print(lines(*setup))
        return 0
    if not any((code / "src").glob("*/labels.py")):
        print("\nThis run was made from code older than this script can rerun (its `poe reproduce` does not print "
              "its own result), so it was not rerun", file=sys.stderr)
        print(lines(*setup), file=sys.stderr)
        return 2
    print("\nSetup successful; rerunning the report and comparing it with the published run (this takes a while)")
    print("\nRun log:", flush=True)
    return int(run(command, cwd=code, env=tool_environment(into, environment)).returncode)  # it ends with the result


if __name__ == "__main__":
    raise SystemExit(main())
