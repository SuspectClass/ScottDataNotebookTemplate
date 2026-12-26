"""The example notebook's guide is generated from its table contracts."""


def test_example_notebook_guide_comes_from_the_export_contract():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "notebooks" / "example_report.py").read_text()
    assert "election_table.guide_markdown()" in source
    assert "precinct_table.guide_markdown()" in source
    assert "display_table(election_display, \"Participation by election\", \"election_summary\", election_table)" in source
