"""About the template's own example notebook; setup deletes this directory, so a project may replace the example."""
def test_example_notebook_guide_comes_from_the_export_contract():
    from pathlib import Path

    source = (Path(__file__).parents[2] / "notebooks" / "example_report.py").read_text()
    assert "election_table.guide_markdown()" in source
    assert "precinct_table.guide_markdown()" in source
    assert "display_table(election_display, \"Participation by election\", \"election_summary\", election_table)" in source
