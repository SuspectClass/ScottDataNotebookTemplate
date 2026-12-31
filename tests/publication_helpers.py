"""What the publishing tests that stay in this project share: a small project, a sealed folder and the command."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from civic_notebook_tools.storage import MANIFEST
from civic_notebook_tools.storage.base import sha256_hex
from notebook_project.commands import PUBLICATIONS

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


REPORT, TABLE = "report.md", "tables/a.tsv"
OFFICIAL = '[locations.official]\nurl = "../published/official"\nmode = "update"\nreport = "demo"\n'



class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.now += timedelta(minutes=1)
        return self.now


def make_folder(root, files=None, *, status="complete", clean=True, unredacted_inputs=(), manifest_extra=None):
    """A folder shaped like `civic_notebook_tools.provenance.seal` output: the artifacts plus manifest.json."""
    files = files if files is not None else {REPORT: b"report", TABLE: b"a\t1\n"}
    root.mkdir(parents=True, exist_ok=True)
    for relative, data in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest = {"schema_version": 3, "kind": "run", "status": status,
                "git": {"commit": "abc123", "clean": clean},
                "inputs": {"in.csv": "00"}, "environment_matches_lock": True,
                "artifacts": {relative: sha256_hex(data) for relative, data in files.items()},
                **(manifest_extra or {})}
    if unredacted_inputs is not None:  # None models a manifest made before the check existed
        manifest["unredacted_inputs"] = list(unredacted_inputs)
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return root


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
    return PUBLICATIONS.main(["--project-root", str(project), *report, *argv])


def with_config(project, official):
    (project / "config" / "reports.toml").write_text(CONFIG.replace(OFFICIAL, official))
    return project / "config" / "reports.toml"


def name_guide_location(config, name):
    text = config.read_text()
    config.write_text(re.sub(r'guide_location = "[^"]*"\n', "", text).replace("[reports.demo]\n", f'[reports.demo]\nguide_location = "{name}"\n'))
