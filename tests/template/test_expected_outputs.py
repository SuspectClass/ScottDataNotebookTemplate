"""The example reports' text must match the copies kept beside this test.

`poe check` runs this, so a change to what a report says shows up as a failure here, and then in the pull request.
When the change is intended, rewrite the copies and review the diff before committing it:

    poetry run poe update-expected

Figures and Word files are not compared (only that they exist): use `poe snapshot compare` for those.
"""
from pathlib import Path

import pytest

from notebook_project.runner import execute
from civic_notebook_tools.storage.guide import PARAMETER

ROOT = Path(__file__).resolve().parents[2]
WHAT_TO_DO = """The example report no longer matches its expected copy.
  - If you did not mean to change the report, fix the code.
  - If you did, run `poetry run poe update-expected`, review `git diff tests/template`
    (only the first differing file is shown above), and commit it with your change."""


@pytest.mark.parametrize("report_id", ["synthetic-voting", "synthetic-voting-earlier"])
def test_report_outputs_are_as_expected(report_id, tmp_path, file_regression):
    # No publication is looked up (the guide's address is given as empty), as in the smoke run.
    run = execute(ROOT, report_id=report_id, output_root=tmp_path, parameters={PARAMETER: ""})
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
