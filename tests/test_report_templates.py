import nbformat
import pytest
from types import SimpleNamespace

from notebook_project.report_templates import render, render_markdown_template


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


@pytest.mark.parametrize('tags', [['data-guide:Bad'], ['data-guide:'], ['data-guide:one', 'data-guide:two'], ['guide-slot:one', 'guide-slot:two']])
def test_guide_tag_validation(tmp_path, tags):
    import nbformat
    from notebook_project.report_templates import render_tagged_markdown_cells
    cells = [nbformat.v4.new_markdown_cell('Text', metadata={'tags': tags})]
    path = tmp_path / 'guide.ipynb'
    nbformat.write(nbformat.v4.new_notebook(cells=cells), path)
    with pytest.raises(ValueError):
        render_tagged_markdown_cells('data-guide', {}, notebook_path=path)


def _guide_notebook(tmp_path, *cells):
    path = tmp_path / 'guide.ipynb'
    nbformat.write(nbformat.v4.new_notebook(cells=[
        nbformat.v4.new_markdown_cell(text, metadata={'tags': [tag]}) for tag, text in cells]), path)
    return path


def test_guide_sections_follow_the_notebook_not_their_names(tmp_path):
    from notebook_project.report_templates import render_tagged_markdown_cells
    path = _guide_notebook(tmp_path, ('data-guide:zeta', '{count:,}'), ('data-guide:alpha', 'Second'),
                           ('data-guide:03-numbered-names-still-work', 'Third'))
    assert render_tagged_markdown_cells('data-guide', {'count': 1234}, notebook_path=path) == [
        ('zeta', '1,234'), ('alpha', 'Second'), ('03-numbered-names-still-work', 'Third')]
    with pytest.raises(ValueError, match='placeholder'):
        render_tagged_markdown_cells('data-guide', {}, notebook_path=path)


def test_a_slot_places_its_section_where_the_slot_is(tmp_path):
    from notebook_project.report_templates import render_tagged_markdown_cells
    path = _guide_notebook(tmp_path, ('data-guide:intro', 'Intro'), ('guide-slot:lookup', ''),
                           ('data-guide:methods', 'Methods'), ('data-guide:lookup', 'Lookup'))
    assert [name for name, _ in render_tagged_markdown_cells('data-guide', {}, notebook_path=path)] == [
        'intro', 'lookup', 'methods']


@pytest.mark.parametrize('cells, message', [
    ((('data-guide:one', 'A'), ('guide-slot:two', '')), 'no section'),
    ((('data-guide:one', 'A'), ('guide-slot:one', ''), ('guide-slot:one', '')), 'Duplicate guide slot'),
    ((('data-guide:one', 'A'), ('data-guide:one', 'B')), 'Duplicate guide section')])
def test_guide_slots_and_names_fail_closed(tmp_path, cells, message):
    from notebook_project.report_templates import render_tagged_markdown_cells
    with pytest.raises(ValueError, match=message):
        render_tagged_markdown_cells('data-guide', {}, notebook_path=_guide_notebook(tmp_path, *cells))



VALUES = {"person": SimpleNamespace(name="Ada", team=SimpleNamespace(size=7), _secret="x"),
          "states": ["MI", "OH"], "stats": {"mean": 3.14159, "n": 1200}, "width": 8, "count": 1200}


@pytest.mark.parametrize("template,expected", [
    ("{person.name}", "Ada"),
    ("{person.team.size:03d}", "007"),               # attribute chain with a format specification
    ("{states[0]} and {states[1]}", "MI and OH"),    # index
    ("{stats[mean]:.1f} from {stats[n]:,}", "3.1 from 1,200"),  # key, written without quotes
    ("{count:>{width},}", "   1,200"),               # a placeholder nested in the specification
    ("{person.name!r}", "'Ada'"),                    # conversion
    ("{{literal}} {count}", "{literal} 1200"),
])
def test_attribute_index_and_nested_placeholders(template, expected):
    assert render(template, VALUES, "Template t") == expected


@pytest.mark.parametrize("template", [
    "{missing}", "{missing.x}", "{person.name}{other}",       # root not supplied
    "{person._secret}", "{person.__class__}", "{person.team._x}",  # private attributes
    "{}", "{0}", "{person.}", "{person..name}", "{states[0]x}",  # not a name/lookup chain
    "{count:{missing}}",                                       # nested placeholder is checked too
])
def test_unsupported_or_unknown_placeholders_are_rejected_before_rendering(template):
    with pytest.raises(ValueError, match="missing or unsupported placeholder"):
        render(template, VALUES, "Template t")


@pytest.mark.parametrize("template", ["{states[", "{count", "count}", "{states[0}"])
def test_malformed_braces_are_reported_with_the_template_name(template):
    with pytest.raises(ValueError, match="Template t: malformed placeholder"):
        render(template, VALUES, "Template t")


@pytest.mark.parametrize("template,error", [
    ("{person.nickname}", "AttributeError"),
    ("{states[5]}", "IndexError"),
    ("{stats[median]}", "KeyError"),
    ("{count:.1q}", "ValueError"),                             # bad format specification
])
def test_a_lookup_that_fails_is_reported_with_the_template_name(template, error):
    with pytest.raises(ValueError, match=rf"Template t: could not render \({error}"):
        render(template, VALUES, "Template t")


def test_nothing_is_called_or_evaluated():
    values = {"obj": SimpleNamespace(method=lambda: "RAN")}
    assert "RAN" not in render("{obj.method}", values, "t")  # the bound function is formatted, not run
    with pytest.raises(ValueError, match="unsupported placeholder"):
        render("{obj.method()}", values, "t")
    with pytest.raises(ValueError, match="unsupported placeholder"):
        render("{1+1}", values, "t")


def test_chains_work_in_tagged_templates_and_guide_cells(tmp_path):
    from notebook_project.report_templates import render_tagged_markdown_cells
    path = tmp_path / "chains.ipynb"
    nbformat.write(nbformat.v4.new_notebook(cells=[
        nbformat.v4.new_markdown_cell("{person.name} in {states[1]}", metadata={"tags": ["markdown-template:who"]}),
        nbformat.v4.new_markdown_cell("{stats[n]:,} rows", metadata={"tags": ["data-guide:01-rows"]})]), path)
    assert render_markdown_template("who", VALUES, notebook_path=path) == "Ada in OH"
    assert render_tagged_markdown_cells("data-guide", VALUES, notebook_path=path) == [("01-rows", "1,200 rows")]
