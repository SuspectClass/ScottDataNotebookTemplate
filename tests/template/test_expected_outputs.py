"""The example reports' text must match the copies kept beside this test.

`poe check` runs this, so a change to what a report says shows up as a failure here, and then in the pull request.
When the change is intended, rewrite the copies and review the diff before committing it:

    poetry run poe update-expected

Figures and Word files are not compared (only that they exist): use `poe snapshot compare` for those.
"""
import csv
import json
from pathlib import Path

import pytest

from civic_notebook_tools.project.ignore_patterns import matches_ignore_patterns
from notebook_project.runner import ProjectRunner
from civic_notebook_tools.storage.guide import PARAMETER

ROOT = Path(__file__).resolve().parents[2]
WHAT_TO_DO = """The example report no longer matches its expected copy.
  - If you did not mean to change the report, fix the code.
  - If you did, run `poetry run poe update-expected`, review `git diff tests/template`
    (only the first differing file is shown above), and commit it with your change."""


def check_complete(run: Path) -> None:
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["status"] == "complete" and sorted(manifest["artifacts"]) == sorted(
        path.relative_to(run).as_posix() for path in run.rglob("*")
        if path.is_file() and path.name != "manifest.json" and not matches_ignore_patterns(path)), \
        "A fresh run must be complete and list exactly the files it wrote"


def check_the_synthetic_example(run: Path) -> None:
    """Check the example report against what is known about its synthetic inputs."""
    with (run / "tables" / "election_summary.tsv").open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    assert [(row["Participants"], row["Roster members"]) for row in rows] == [("45", "60"), ("40", "60")], \
        "Synthetic totals differ from independent fixture expectations"
    markdown = (run / "synthetic-voting.md").read_text()
    assert not [text for text in ("INTERNAL_DIAGNOSTIC", "{roster_size", "{focus_") if text in markdown], \
        "Internal output or unresolved template leaked into report"
    # The summary is calculated late but must sit before the first section that follows the introduction.
    assert 0 <= markdown.find("**Summary.**") < markdown.find("The frozen roster contains"), \
        "The deferred summary must appear in its slot, before the overview"
    guide = (run / "synthetic-voting-data-and-methods.md").read_text()
    assert "## Input tables and validation" not in markdown and "## Precinct calculations and Table 2" not in markdown, \
        "Guide details leaked into main report"
    generated = ("Table `election_summary`:", "Artifact: `tables/precinct_summary.tsv`.", "* **`Participation (%)`**",
                 "Unit: percent (0-100), one decimal.")
    assert all(text in guide for text in generated) and "The roster has 60 rows" in guide \
        and "numerators sum to 40" in guide and "{roster_size" not in guide, "Guide calculations missing or unresolved"
    assert not (run / "snapshot").exists(), "Inputs and source are not copied into the run"


@pytest.mark.parametrize("report_id", ["synthetic-voting", "synthetic-voting-earlier"])
def test_report_outputs_are_as_expected(report_id, tmp_path, file_regression):
    # No publication is looked up (the guide's address is given as empty), so a developer's
    # config/reports.local.toml cannot change what is checked.
    run = ProjectRunner(ROOT).execute(report_id, output_root=tmp_path, parameters={PARAMETER: ""})
    check_complete(run)
    if report_id == "synthetic-voting":
        check_the_synthetic_example(run)
    difference = ""
    try:
        files = sorted(path.relative_to(run).as_posix() for path in run.rglob("*") if path.is_file())
        # One list of the files written, so that an added or missing one fails too.
        file_regression.check("\n".join(files) + "\n", basename=f"{report_id}--files", extension=".txt")
        for name in files:
            path = run / name
            if path.suffix in (".md", ".tsv"):
                file_regression.check(path.read_text(encoding="utf-8"), encoding="utf-8",
                                      basename=f"{report_id}--{path.stem}", extension=path.suffix)
    except (AssertionError, pytest.fail.Exception) as error:
        difference = str(error)
    if difference:  # outside the except block, so that pytest does not print the difference twice
        pytest.fail(f"{difference}\n\n{WHAT_TO_DO}", pytrace=False)
