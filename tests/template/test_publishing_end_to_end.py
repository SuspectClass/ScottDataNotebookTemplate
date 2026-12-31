"""The publishing commands, run for real on a copy of the template that publishes to local folders.

Snapshots do not exercise publishing, so this is what says a change to it still works: each step is the
command a person types, run as its own process, in a throwaway Git checkout. It writes only to the
temporary directory, and its processes cannot look up other hosts (a push otherwise asks GitHub
whether the reproduce script can be fetched).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parents[2]
REPORT = "synthetic-voting"
FILES = ("pyproject.toml", "poetry.lock", "jupytext.toml", "README.md", ".gitignore", "config/reports.toml",
         "notebooks/example_report.py")
FOLDERS = ("src", "examples", "scripts")
# Python imports `sitecustomize` at startup, so this reaches every process the commands start.
NO_NETWORK = '''import socket

_getaddrinfo = socket.getaddrinfo


def local_only(host, *args, **kwargs):
    if host not in (None, "localhost", "127.0.0.1", "::1"):
        raise socket.gaierror(f"the publishing test has no network: {host}")
    return _getaddrinfo(host, *args, **kwargs)


socket.getaddrinfo = local_only
'''


class Checkout:
    def __init__(self, base: Path):
        self.root, self.published = base / "project", base / "published"
        for name in FILES:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(TEMPLATE / name, self.root / name)
        for name in FOLDERS:
            shutil.copytree(TEMPLATE / name, self.root / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        # Outside the project, as a person's own locations are, and in the untracked local file.
        (self.root / "config/reports.local.toml").write_text(
            f'[locations.official]\nurl = "{self.published / "report"}"\nmode = "update"\n'
            f'report = "{REPORT}"\ndata = "data"\n'
            f'[locations.data]\nurl = "{self.published / "data"}"\nmode = "update"\n')
        offline = base / "offline"
        offline.mkdir()
        (offline / "sitecustomize.py").write_text(NO_NETWORK)
        self.environment = {name: value for name, value in os.environ.items() if name != "NOTEBOOK_PROJECT_ROOT"}
        self.environment |= {"PYTHONPATH": os.pathsep.join((str(offline), str(self.root / "src"))),
                             "PYTHONDONTWRITEBYTECODE": "1"}
        for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "start")):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                           cwd=self.root, check=True, capture_output=True)

    def run(self, module: str, *args: str, status: int = 0) -> str:
        done = subprocess.run([sys.executable, "-m", f"notebook_project.{module}", *args], cwd=self.root,
                              env=self.environment, capture_output=True, text=True, timeout=600)
        output = done.stdout + done.stderr
        assert done.returncode == status, f"{module} {' '.join(args)} exited {done.returncode}:\n{output[-4000:]}"
        return output


@pytest.fixture
def checkout(tmp_path):
    return Checkout(tmp_path)


def test_a_published_run_can_be_checked_fetched_and_reproduced(checkout, tmp_path):
    checkout.run("commands", "execute", "--report", REPORT)
    checkout.run("commands", "data", "--report", REPORT, "push", "--yes")
    assert "could not be checked" in checkout.run("commands", "publications", "push", "--to", "official")  # no network
    checkout.run("commands", "publications", "verify", "--at", "official")

    pulled = tmp_path / "pulled"
    checkout.run("commands", "publications", "pull", "--from", "official", "--to", str(pulled))
    checkout.run("commands", "compare-exports", str(pulled), str(checkout.root / "exports" / REPORT))
    output = checkout.run("commands", "reproduce", str(pulled))
    assert "Downloading the input data the publication names" in output
    assert "identical" in output

    # A published file changed behind the publication's back cannot be fetched as published. (`verify`
    # does not see it in a local folder, whose history it trusts.)
    published = next(checkout.published.glob("report/tables/*.tsv"))
    published.write_text(published.read_text() + "extra\n")
    checkout.run("commands", "publications", "pull", "--from", "official", "--to", str(tmp_path / "again"), status=1)


def test_build_and_publish_then_reproduce_published(checkout):
    checkout.run("commands", "build-and-publish", "--to", "official", "--yes")
    output = checkout.run("commands", "reproduce-published", "--from", "official")
    assert "identical" in output
