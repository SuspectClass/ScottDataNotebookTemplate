import nbformat
import pytest
from notebook_project.report_templates import render_markdown_template


def notebook(tmp_path, source="Count {count:,}; rate {rate:.1f}%; braces {{ok}}", duplicate=False):
    cells = [nbformat.v4.new_markdown_cell(source, metadata={"tags": ["markdown-template:summary"]})]
    if duplicate:
        cells.append(nbformat.v4.new_markdown_cell(source, metadata={"tags": ["markdown-template:summary"]}))
    path = tmp_path / "template.ipynb"
    nbformat.write(nbformat.v4.new_notebook(cells=cells), path)
    return path


def test_formats_and_escaping(tmp_path):
    text = render_markdown_template("summary", {"count": 1000, "rate": 50.25}, notebook_path=notebook(tmp_path))
    assert text == "Count 1,000; rate 50.2%; braces {ok}"


@pytest.mark.parametrize("case", ["missing_tag", "missing_value", "duplicate", "attribute"])
def test_clear_template_failures(tmp_path, case):
    path = notebook(tmp_path, "{person.name}" if case == "attribute" else "{count}", case == "duplicate")
    with pytest.raises(ValueError):
        render_markdown_template("absent" if case == "missing_tag" else "summary", {}, notebook_path=path)
