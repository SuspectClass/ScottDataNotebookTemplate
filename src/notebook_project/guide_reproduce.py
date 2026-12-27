"""The guide's "Reproducibility check": the one command that reruns a published report from nothing."""

from __future__ import annotations

from .storage.bootstrap import REPOSITORY, command


def reproduce_section(publication: str, ref: str) -> str:
    """The Markdown for the end of a guide section (it starts with a blank line, so the cell ends with the placeholder on its last line), or "" when the run was not given a publication to point at.

    `publication` is the notebook parameter `REPRODUCE_PUBLICATION` (set by the runner from the report's `guide_location`, see
    `storage/guide.py`), and `ref` is the tag of this repository that holds the hosted script, so the
    guide's text does not change from one commit to the next.
    """
    if not publication:
        return ""
    return (
        "\n\n### Reproducibility check\n\n"
        "Anyone can rerun this report from the code and data it was made from and check that the new outputs match "
        f"the published ones. With [git](https://git-scm.com/), [Poetry](https://python-poetry.org/) and "
        f"[pandoc](https://pandoc.org/) installed (see the [project README](https://github.com/{REPOSITORY}#readme)), "
        f"run this in a terminal:\n\n```\n{command(ref, publication)}\n```\n\n"
        "It downloads the published report, the code that produced it and the input data (linked inputs from their "
        "publishers, checked against the hashes this run recorded), installs the code's locked environment, reruns "
        "the analysis and compares the results. It ends by saying whether the outputs are identical."
    )
