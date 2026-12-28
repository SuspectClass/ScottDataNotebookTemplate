"""A small project of the tests' own, so they do not depend on the reports and notebooks a project keeps."""
from pathlib import Path
import shutil

CONFIG = '''[reports.synthetic-voting]
source = "notebooks/example_report.py"
slug = "synthetic-voting"
title = "Sample voting report"
input_root = "examples/data"
guide_sections = ["introduction", "inputs", "elections"]
required_templates = ["summary", "overview"]

[storage]
default = "official"

[locations.official]
url = "published/official"
mode = "update"
'''

NOTEBOOK = '''# %% [markdown] tags=["markdown-template:overview"]
# A sample report.

# %% tags=["parameters"]
INPUT_ROOT = None
OUTPUT_ROOT = "exports/synthetic-voting"
AUTOMATED_RUN = False
ELECTIONS = ["2024-11-05", "2025-11-04"]
FOCUS_ELECTION = "2025-11-04"
REPRODUCE_PUBLICATION = ""

# %%
from civic_notebook_tools.provenance.input_files import InputFiles

inputs = InputFiles(INPUT_ROOT or "examples/data", OUTPUT_ROOT if AUTOMATED_RUN else None)
inputs.file("voters.csv"), inputs.file("participation.csv")
'''


def make_sample_project(root: Path) -> Path:
    """Write the sample project into `root`, with the repository's own lockfile so runs match the environment."""
    repository = Path(__file__).resolve().parents[1]
    for name, text in (("config/reports.toml", CONFIG), ("notebooks/example_report.py", NOTEBOOK)):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    for name in ("pyproject.toml", "poetry.lock", "jupytext.toml"):
        shutil.copy2(repository / name, root / name)
    shutil.copytree(repository / "examples/data", root / "examples/data")
    return root
