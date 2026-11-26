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


@pytest.mark.parametrize('tags', [['data-guide:bad'], ['data-guide:01-one', 'data-guide:02-two'], ['data-guide:01-one', 'data-guide:01-two']])
def test_guide_tag_validation(tmp_path, tags):
    import nbformat
    from notebook_project.report_templates import render_tagged_markdown_cells
    cells = [nbformat.v4.new_markdown_cell('Text', metadata={'tags': tags})]
    path = tmp_path / 'guide.ipynb'
    nbformat.write(nbformat.v4.new_notebook(cells=cells), path)
    with pytest.raises(ValueError):
        render_tagged_markdown_cells('data-guide', {}, notebook_path=path)


def test_ordered_guide_rendering(tmp_path):
    import nbformat
    from notebook_project.report_templates import render_tagged_markdown_cells
    path = tmp_path / 'guide.ipynb'
    nbformat.write(nbformat.v4.new_notebook(cells=[
        nbformat.v4.new_markdown_cell('{count:,}', metadata={'tags': ['data-guide:10-later']}),
        nbformat.v4.new_markdown_cell('First', metadata={'tags': ['data-guide:02-first']})]), path)
    assert render_tagged_markdown_cells('data-guide', {'count': 1234}, notebook_path=path) == [('02-first', 'First'), ('10-later', '1,234')]
    with pytest.raises(ValueError, match='placeholder'):
        render_tagged_markdown_cells('data-guide', {}, notebook_path=path)


def test_duplicate_guide_orders_across_cells(tmp_path):
    from notebook_project.report_templates import render_tagged_markdown_cells
    path = tmp_path / "duplicate.ipynb"
    nbformat.write(nbformat.v4.new_notebook(cells=[
        nbformat.v4.new_markdown_cell("One", metadata={"tags": ["data-guide:1-one"]}),
        nbformat.v4.new_markdown_cell("Two", metadata={"tags": ["data-guide:01-two"]})]), path)
    with pytest.raises(ValueError, match="Duplicate"):
        render_tagged_markdown_cells("data-guide", {}, notebook_path=path)
