"""Download a file from an https link, keeping it only if its SHA-256 is the one expected.

Used when pulling published data: an input recorded as a link is not stored in the location, so it is fetched again
from its URL. The bytes go to a `.part` file beside the destination and are moved into place only when the hash
matches, so a link that now serves different bytes leaves nothing behind.
"""
import hashlib
import urllib.request
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO

CHUNK = 1 << 20
Opener = Callable[[str], AbstractContextManager[BinaryIO]]


def open_url(url: str) -> AbstractContextManager[BinaryIO]:
    if not url.startswith("https://"):
        raise ValueError(f"{url} is not an https:// link")
    response: AbstractContextManager[BinaryIO] = urllib.request.urlopen(url, timeout=60)  # noqa: S310  (https only, checked above)
    return response


def download(url: str, destination: Path, sha256: str, *, opener: Opener | None = None) -> int:
    """Write `url` to `destination` if it hashes to `sha256`; return its size. Otherwise raise and keep nothing."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    hasher = hashlib.sha256()
    size = 0
    try:
        with (opener or open_url)(url) as source, part.open("wb") as out:
            while chunk := source.read(CHUNK):
                hasher.update(chunk)
                out.write(chunk)
                size += len(chunk)
        if hasher.hexdigest() != sha256:
            raise ValueError(f"what {url} serves now is not the file that was published (its SHA-256 is "
                             f"{hasher.hexdigest()[:12]}, expected {sha256[:12]})")
        part.replace(destination)
    finally:
        part.unlink(missing_ok=True)
    return size
