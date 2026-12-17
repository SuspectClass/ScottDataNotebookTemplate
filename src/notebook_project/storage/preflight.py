"""What a publisher should know when a run is pushed: will the line that reproduces it from nothing work for others?

Each check returns plain sentences for what is wrong, or nothing, and none of them stops the push: a run may be
published to a place that is not meant to be read anonymously, or from a commit that is about to be pushed.
"""
from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, BinaryIO

Opener = Callable[[urllib.request.Request], BinaryIO]


def head_commit(code_dir: Path) -> str | None:
    """The commit checked out in `code_dir`, if it is a git checkout."""
    try:
        done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=code_dir, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def script_not_fetchable(url: str, opener: Opener | None = None) -> str | None:
    """A sentence if GitHub does not serve the script at `url` (the repository is private, or the ref is not pushed)."""
    try:
        with (opener or open_url)(urllib.request.Request(url, headers={"Range": "bytes=0-255"})):
            return None
    except urllib.error.HTTPError as error:
        return (f"the script cannot be fetched from GitHub (HTTP {error.code}); the repository must be public "
                "and the commit pushed")
    except (urllib.error.URLError, OSError):
        return "the script could not be checked (no connection?)"


def commit_not_pushed(code_dir: Path, commit: str, what: str = "the run was made from") -> str | None:
    """A sentence if `commit` (`what` it is the commit of) is on no remote branch this checkout knows of, so a clone
    or a download from GitHub cannot reach it."""
    if not commit:
        return None
    try:
        done = subprocess.run(["git", "branch", "--remotes", "--contains", commit], cwd=code_dir,
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode == 0 and done.stdout.strip():
        return None
    return f"commit {commit[:7]}, which {what}, is not on a remote branch you have fetched, so it cannot be fetched from GitHub"


def data_differences(inputs: Mapping[str, str], record: Mapping[str, Any]) -> list[str]:
    """Sentences for the inputs the run used that the published data (its `data-publication.json`) lacks or holds
    in another version."""
    held = {f["path"]: f.get("sha256") for f in record.get("files", [])}
    missing = sorted(name for name in inputs if name not in held)
    changed = sorted(name for name, digest in inputs.items() if name in held and held[name] != digest)
    notes = []
    if missing:
        notes.append(f"the published data has no {listed(missing)}")
    if changed:
        notes.append(f"the published data holds another version of {listed(changed)}")
    return notes


def listed(names: list[str]) -> str:
    return ", ".join(names[:4]) + (f" (+{len(names) - 4} more)" if len(names) > 4 else "")


def open_url(request: urllib.request.Request) -> BinaryIO:
    return urllib.request.urlopen(request, timeout=20)  # type: ignore[no-any-return]


def not_readable_anonymously(urls: Mapping[str, str], opener: Opener | None = None) -> list[str]:
    """Sentences for the files (named by `urls`: what it is -> where an anonymous visitor would fetch it) that come
    back as a web page, which is what Google sends for a file it will not give without a sign-in."""
    notes = []
    for what, url in urls.items():
        try:
            with (opener or open_url)(urllib.request.Request(url, headers={"Range": "bytes=0-1023"})) as response:
                head = response.read(1024)
                kind = response.headers.get_content_type() if hasattr(response, "headers") else ""
        except urllib.error.HTTPError as error:
            notes.append(f"{what} cannot be fetched without a Google sign-in (HTTP {error.code})")
            continue
        except (urllib.error.URLError, OSError):
            notes.append(f"{what} could not be checked (no connection?)")
            continue
        if kind == "text/html" or head.lstrip()[:5].lower() in (b"<!doc", b"<html"):
            notes.append(f"{what} cannot be fetched without a Google sign-in")
    return notes


def record_of(raw: bytes) -> dict[str, Any]:
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}
