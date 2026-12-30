"""Sign in to Google and connect `GDriveStorage` to the real Drive API.

    poe gdrive-login          # once: opens a browser to approve read access to Drive
    poe gdrive-login --write  # to publish to Drive too (needs full Drive access; sign in again)
    python -m notebook_project.storage.gdrive_google --print-token   # a short-lived access token for the saved sign-in

Each person supplies their own OAuth client (a "Desktop app" client, downloaded as JSON) at
`~/.config/notebook-project/google_client.json`; the sign-in token is kept beside it in
`google_token.json`. Neither is ever inside the repository. The libraries are in the optional
`storage` Poetry group (`poetry install --with storage`) and are imported only when used.
"""

from __future__ import annotations

import argparse
import mimetypes
import os
import re
import sys
from pathlib import Path
from typing import Any

from civic_notebook_tools.storage.base import NotFound, StorageAuthError, StorageError

from ..publishing import REPOSITORY
from .gdrive import FOLDER_CONTENT_TYPE

CONFIG_DIR = Path(os.environ.get("NOTEBOOK_PROJECT_CONFIG_DIR", "~/.config/notebook-project")).expanduser()  # one sign-in per person, shared by their projects
CLIENT_FILE = CONFIG_DIR / "google_client.json"
TOKEN_FILE = CONFIG_DIR / "google_token.json"
READ_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
WRITE_SCOPE = "https://www.googleapis.com/auth/drive"  # Drive has no narrower scope that can update existing files
WRITE_SCOPES = [WRITE_SCOPE]

_ID = re.compile(r"[A-Za-z0-9_-]+")
FILE_FIELDS = "id,name,mimeType,size,md5Checksum,sha256Checksum,headRevisionId,contentRestrictions"
REVISION_FIELDS = "id,modifiedTime,size,md5Checksum,keepForever"


SETUP_HELP = (
    "To make one, in Google Cloud Console (https://console.cloud.google.com/): create or choose a project; enable the "
    "Google Drive API; set up the OAuth consent screen and add yourself as a test user; then Credentials > Create "
    "credentials > OAuth client ID, type 'Desktop app'; download its JSON. Details: "
    f"https://github.com/{REPOSITORY}#google-drive"
)


def _libraries() -> None:
    try:
        import google_auth_oauthlib  # noqa: F401
        import googleapiclient  # noqa: F401
    except ImportError as error:
        raise StorageAuthError("Google Drive needs the optional libraries: run `poetry install --with storage`. "
                               f"Setup steps: https://github.com/{REPOSITORY}#google-drive") from error


def login(client_file: Path = CLIENT_FILE, token_file: Path = TOKEN_FILE, scopes: list[str] = READ_SCOPES) -> Path:
    """Open a browser to approve access and save the token. Needs a person at the machine."""
    _libraries()
    if not client_file.is_file():
        raise StorageAuthError(f"No Google OAuth client at {client_file}. Save a 'Desktop app' OAuth client's JSON "
                               f"there. {SETUP_HELP}")
    from google_auth_oauthlib.flow import InstalledAppFlow

    credentials = InstalledAppFlow.from_client_secrets_file(str(client_file), scopes).run_local_server(port=0)
    _save(token_file, credentials.to_json())
    return token_file


def _save(token_file: Path, text: str) -> None:
    token_file.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # the token is a credential
    with os.fdopen(descriptor, "w") as stream:
        stream.write(text)


def credentials(token_file: Path = TOKEN_FILE, write: bool = False) -> Any:
    """The saved sign-in, refreshed if it has expired. `write` needs the sign-in made with `--write`."""
    _libraries()
    if not token_file.is_file():
        raise StorageAuthError("Not signed in to Google Drive: run `poetry run poe gdrive-login`")
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_file(str(token_file))  # with the scopes it was granted
    if write and WRITE_SCOPE not in (creds.scopes or []):
        raise StorageAuthError("This Google sign-in is read-only: run `poetry run poe gdrive-login --write`")
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError as error:
            raise StorageAuthError("The Google sign-in has expired or was revoked: run `poetry run poe gdrive-login`"
                                 ) from error
        _save(token_file, creds.to_json())
    return creds


class GDriveClient:
    """Calls to the Drive v3 API, made with Google's client library.

    `service` is what googleapiclient.discovery.build returns.
    """

    def __init__(self, service: Any):
        self.service = service

    @staticmethod
    def _valid(identifier: str) -> str:
        """A folder id goes into a query string, so it must be only what a Drive id is made of."""
        if not _ID.fullmatch(identifier):
            raise StorageError(f"Not a Drive folder id: {identifier!r}")
        return identifier

    def _execute(self, request: Any, what: str) -> Any:
        from googleapiclient.errors import HttpError

        try:
            return request.execute()
        except HttpError as error:
            if error.resp.status == 404:
                raise NotFound(f"Not found in Drive: {what}") from error
            raise StorageError(f"Drive refused the request for {what}: {error}") from error

    def list_children(self, folder_id: str) -> list[dict[str, Any]]:
        query = f"'{self._valid(folder_id)}' in parents and trashed = false"
        items: list[dict[str, Any]] = []
        token = None
        while True:
            page = self._execute(self.service.files().list(
                q=query, fields=f"nextPageToken, files({FILE_FIELDS})", pageSize=1000, pageToken=token,
                supportsAllDrives=True, includeItemsFromAllDrives=True), f"folder {folder_id}")
            items.extend(page.get("files", []))
            token = page.get("nextPageToken")
            if not token:
                return items

    def download_bytes(self, file_id: str) -> bytes:
        return bytes(self._execute(self.service.files().get_media(
            fileId=file_id, supportsAllDrives=True), f"file {file_id}"))

    def list_revisions(self, file_id: str) -> list[dict[str, Any]]:
        revisions: list[dict[str, Any]] = []
        token = None
        while True:
            page = self._execute(self.service.revisions().list(
                fileId=file_id, fields=f"nextPageToken, revisions({REVISION_FIELDS})",
                pageSize=200, pageToken=token), f"revisions of {file_id}")
            revisions.extend(page.get("revisions", []))
            token = page.get("nextPageToken")
            if not token:
                return revisions

    def download_revision_bytes(self, file_id: str, revision_id: str) -> bytes:
        return bytes(self._execute(self.service.revisions().get_media(
            fileId=file_id, revisionId=revision_id), f"revision {revision_id} of {file_id}"))

    # -- writing -----------------------------------------------------------------

    def create_folder(self, parent_id: str, name: str) -> dict[str, Any]:
        body = {"name": name, "mimeType": FOLDER_CONTENT_TYPE, "parents": [self._valid(parent_id)]}
        item: dict[str, Any] = self._execute(self.service.files().create(
            body=body, fields=FILE_FIELDS, supportsAllDrives=True), f"folder {name}")
        return item

    def create_file(self, parent_id: str, name: str, data: bytes, *, keep: bool = False) -> dict[str, Any]:
        """A new file. With `keep`, its first revision never expires."""
        item: dict[str, Any] = self._execute(self.service.files().create(
            body={"name": name, "parents": [self._valid(parent_id)]}, media_body=_media(name, data),
            fields=FILE_FIELDS, keepRevisionForever=keep, supportsAllDrives=True), f"file {name}")
        return item

    def update_file(self, file_id: str, name: str, data: bytes, *, keep: bool = False) -> dict[str, Any]:
        """New content for the file `name`: a new revision, the same id."""
        item: dict[str, Any] = self._execute(self.service.files().update(
            fileId=file_id, media_body=_media(name, data), fields=FILE_FIELDS, keepRevisionForever=keep,
            supportsAllDrives=True), f"file {file_id}")
        return item

    def set_lock(self, file_id: str, locked: bool, reason: str = "") -> dict[str, Any]:
        """Lock the file against edits (a content restriction: no change to its content or name, new revisions or
        comments, for anyone, the owner too), or unlock it. Moving it and changing who it is shared with stay possible."""
        restriction = {"readOnly": locked, **({"reason": reason} if locked and reason else {})}
        item: dict[str, Any] = self._execute(self.service.files().update(
            fileId=file_id, body={"contentRestrictions": [restriction]}, fields=FILE_FIELDS,
            supportsAllDrives=True), f"file {file_id}")
        return item

    def keep_revision(self, file_id: str, revision_id: str) -> None:
        self._execute(self.service.revisions().update(
            fileId=file_id, revisionId=revision_id, body={"keepForever": True}), f"revision {revision_id} of {file_id}")

    def rename(self, file_id: str, name: str) -> None:
        """A new name for a file or folder: its id, and so every link to it, stays the same."""
        self._execute(self.service.files().update(
            fileId=file_id, body={"name": name}, supportsAllDrives=True), f"file {file_id}")

    def trash(self, file_id: str) -> None:
        self._execute(self.service.files().update(
            fileId=file_id, body={"trashed": True}, supportsAllDrives=True), f"file {file_id}")


def _media(name: str, data: bytes) -> Any:
    """An upload of `data`, typed by the file name's extension."""
    from googleapiclient.http import MediaInMemoryUpload

    kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return MediaInMemoryUpload(data, mimetype=kind, resumable=False)


def connect(token_file: Path = TOKEN_FILE, write: bool = False) -> GDriveClient:
    """A Drive client for the saved sign-in."""
    creds = credentials(token_file, write)
    from googleapiclient.discovery import build

    return GDriveClient(build("drive", "v3", credentials=creds, cache_discovery=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gdrive-login", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true",
                        help="Also allow publishing to Drive (full Drive access instead of read-only)")
    parser.add_argument("--print-token", action="store_true",
                        help="Print a short-lived access token for the saved sign-in instead of signing in "
                             "(for `GOOGLE_ACCESS_TOKEN` to read a private folder with the reproduce script)")
    args = parser.parse_args(argv)
    try:
        if args.print_token:
            print(credentials().token)
            return 0
        token = login(scopes=WRITE_SCOPES if args.write else READ_SCOPES)
    except StorageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"Signed in. The token is saved at {token}; "
          + ("read and write access to Drive." if args.write else "read access to Drive only."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
