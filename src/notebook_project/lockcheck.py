"""Check that the installed environment is the one poetry.lock describes.

A manifest records the lockfile's hash, so it can only vouch for the environment if the
packages that actually ran match that lockfile. `drift` lists every difference; an empty
list means every installed package is in the lock at a locked version.
"""

from __future__ import annotations

import importlib.metadata
import re
import tomllib
from pathlib import Path

# Installed alongside the environment rather than by the lock, or the project itself.
# en-core-web-sm is the spaCy model the README has people install with `spacy download`
# for the optional redaction group; the report run does not use it.
UNLOCKED = {"pip", "setuptools", "wheel", "flock-data", "en-core-web-sm"}


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def locked_versions(lock: Path) -> dict[str, set[str]]:
    """``{package: versions}`` from poetry.lock (a package can be locked at several versions)."""
    packages: dict[str, set[str]] = {}
    for entry in tomllib.loads(lock.read_text(encoding="utf-8")).get("package", []):
        packages.setdefault(normalized(entry["name"]), set()).add(entry["version"])
    return packages


def drift(lock: Path) -> list[str]:
    """Differences between the installed packages and the lock, one line each."""
    locked = locked_versions(lock)
    problems = []
    for dist in importlib.metadata.distributions():
        name = normalized(dist.metadata["Name"] or "")
        if not name or name in UNLOCKED:
            continue
        if name not in locked:
            problems.append(f"{name} {dist.version} is installed but not in the lock")
        elif dist.version not in locked[name]:
            problems.append(f"{name} {dist.version} is installed, the lock has {', '.join(sorted(locked[name]))}")
    return sorted(problems)
