from notebook_project import cli


def test_materialize_writes_beside_the_reports_own_source(sample_root):
    """A second report's copy must not take the first notebook's name: `jupytext --sync` would then
    write it over the first notebook's source."""
    config = sample_root / "config" / "reports.toml"
    config.write_text(config.read_text() + '''
[reports.turnout]
source = "notebooks/turnout.py"
slug = "turnout"
title = "Turnout"
input_root = "examples/data"
required_templates = []
''')
    (sample_root / "notebooks" / "turnout.py").write_text("# %% tags=[\"parameters\"]\nVALUE = 1\n")
    assert cli.main(["--project-root", str(sample_root), "materialize", "--report", "turnout"]) == 0
    assert (sample_root / "notebooks" / "turnout.ipynb").is_file()
    assert not (sample_root / "notebooks" / "example_report.ipynb").exists()
