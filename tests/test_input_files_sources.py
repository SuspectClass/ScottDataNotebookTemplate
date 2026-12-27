"""`InputFiles` remembers what was read, for the guide's list of inputs."""
from notebook_project.input_sources import COLUMNS
from notebook_project.input_files import InputFiles


def make_root(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "a.csv").write_text("a\n")
    (tmp_path / "b.csv").write_text("b\n")
    (tmp_path / "data" / "input_sources.csv").write_text("\n".join([",".join(COLUMNS), *(
        ",".join({"source_file": name, "title": name.upper(), "capture_basis": "x", "sha256": "0"}.get(c, "") for c in COLUMNS)
        for name in ("a.csv", "b.csv"))]) + "\n")


def test_only_the_files_that_were_read_are_listed(tmp_path):
    make_root(tmp_path)
    inputs = InputFiles(tmp_path)
    assert inputs.read == set()
    inputs.file("a.csv")
    assert inputs.read == {"a.csv"} and inputs.sources_markdown("data/input_sources.csv") == "- **A.CSV** (`a.csv`)."
    inputs.files("*.csv")  # a pattern reads every match
    assert inputs.read == {"a.csv", "b.csv"} and inputs.sources_markdown("data/input_sources.csv").count("\n") == 1
