import nbformat
import pytest

from notebook_project import deferred_markdown
from notebook_project.report_display import MIME, deferred_markdown as publish
from notebook_project.report_export import export_notebook


@pytest.fixture
def root(sample_root):
    return sample_root


def export_report(path, destination, report):
    export_notebook(nbformat.read(path, as_version=4), destination, report)


def slot(name="summary", *tags, source="{value}", cell_type="markdown"):
    metadata = {"tags": [f"deferred-markdown:{name}", *tags]}
    return (nbformat.v4.new_markdown_cell if cell_type == "markdown" else nbformat.v4.new_code_cell)(source, metadata=metadata)


def value(name="summary", text="Final text"):
    cell = nbformat.v4.new_code_cell("deferred_markdown(...)", execution_count=1)
    cell.outputs = [nbformat.v4.new_output("display_data", data={MIME: {"kind": "deferred", "name": name, "text": text}})]
    return cell


def notebook(*cells):
    return nbformat.v4.new_notebook(cells=list(cells))


def test_a_cell_is_a_slot_only_with_one_tag_on_a_visible_markdown_cell():
    assert deferred_markdown.slot_name(nbformat.v4.new_markdown_cell("plain")) is None
    assert deferred_markdown.slot_name(slot()) == "summary"
    assert deferred_markdown.slot_name(slot("summary", "markdown-template:summary")) == "summary"  # may double as the template
    for bad in (slot(cell_type="code"), slot("a", "deferred-markdown:b"), slot("summary", "report_internal"),
                nbformat.v4.new_markdown_cell("x", metadata={"tags": ["deferred-markdown:"]})):
        with pytest.raises(ValueError, match="one Markdown cell with one slot tag"):
            deferred_markdown.slot_name(bad)


def test_every_slot_needs_exactly_one_value_and_every_value_a_slot():
    assert deferred_markdown.resolve(notebook(slot(), value())) == {"summary": "Final text"}
    with pytest.raises(ValueError, match=r"Missing final Markdown for \['summary'\]"):
        deferred_markdown.resolve(notebook(slot()))
    with pytest.raises(ValueError, match=r"no source slot: \['summary'\]"):
        deferred_markdown.resolve(notebook(value()))
    with pytest.raises(ValueError, match="Duplicate deferred Markdown value: summary"):
        deferred_markdown.resolve(notebook(slot(), value(), value()))
    with pytest.raises(ValueError, match="Duplicate deferred-markdown slot: summary"):
        deferred_markdown.resolve(notebook(slot(), slot(), value()))
    with pytest.raises(ValueError, match="must be a string"):
        deferred_markdown.resolve(notebook(slot(), value(text=None)))


def test_deferred_markdown_publishes_a_deferred_payload_with_a_preview(monkeypatch):
    seen = []
    monkeypatch.setattr("notebook_project.report_display.emit", lambda payload, **kwargs: seen.append((payload, kwargs)))
    publish("Final", "summary")
    publish("", "off")
    assert seen == [({"kind": "deferred", "name": "summary", "text": "Final"}, {"text/markdown": "Final"}),
                    ({"kind": "deferred", "name": "off", "text": ""}, {})]
    with pytest.raises(ValueError):
        publish("x", "Not A Name")


def deferred_export(executed, report, tmp_path, *, text="Late summary", edit=None):
    """The shared fixture notebook with 'summary' turned into a slot near the top, filled at the very end."""
    nb = nbformat.read(executed, as_version=4)
    summary_value = next(c for c in nb.cells if c.cell_type == "code" and any(
        o.get("data", {}).get(MIME, {}).get("name") == "summary" for o in c.outputs))
    nb.cells.remove(summary_value)
    template = next(c for c in nb.cells if "markdown-template:summary" in c.metadata.get("tags", []))
    template.metadata["tags"].append("deferred-markdown:summary")
    late = value("summary", text)
    nb.cells.append(late)
    if edit:
        edit(nb)
    path = tmp_path / "deferred.ipynb"
    nbformat.write(nb, path)
    destination = tmp_path / "out"
    export_report(path, destination, report)
    return (destination / f"{report.slug}.md").read_text()


def test_the_late_text_appears_where_the_slot_cell_is(executed, report, tmp_path):
    markdown = deferred_export(executed, report, tmp_path)
    assert "Late summary" in markdown and "{value}" not in markdown
    assert markdown.index("Late summary") < markdown.index("Rendered overview")  # slot position, not value position
    assert markdown.count("Late summary") == 1


def test_an_empty_value_omits_the_block_but_still_satisfies_the_required_template(executed, report, tmp_path):
    markdown = deferred_export(executed, report, tmp_path, text="")
    assert "Late summary" not in markdown and "{value}" not in markdown and "Rendered overview" in markdown


@pytest.mark.parametrize("fault,message", [
    ("no_value", "Missing final Markdown"),
    ("duplicate_value", "Duplicate deferred Markdown value"),
    ("stray_value", "no source slot"),
])
def test_export_fails_clearly_when_slots_and_values_disagree(executed, report, tmp_path, fault, message):
    def edit(nb):
        if fault == "no_value":
            nb.cells.pop()
        elif fault == "duplicate_value":
            nb.cells.append(value("summary", "again"))
        else:
            nb.cells.append(value("elsewhere", "orphan"))
    with pytest.raises(ValueError, match=message):
        deferred_export(executed, report, tmp_path, edit=edit)


def test_a_partial_export_leaves_an_unfilled_slot_out_and_lists_it(executed, report, tmp_path):
    """Previewing work in progress: the cell that fills the slot has not run yet."""
    nb = nbformat.read(executed, as_version=4)
    summary_value = next(c for c in nb.cells if c.cell_type == "code" and any(
        o.get("data", {}).get(MIME, {}).get("name") == "summary" for o in c.outputs))
    nb.cells.remove(summary_value)
    next(c for c in nb.cells if "markdown-template:summary" in c.metadata.get("tags", [])).metadata["tags"].append(
        "deferred-markdown:summary")
    destination = tmp_path / "partial"
    with pytest.raises(ValueError, match="Missing final Markdown"):  # a complete export still insists
        export_notebook(nb, tmp_path / "complete", report)
    missing = export_notebook(nb, destination, report, partial=True)
    assert any("summary" in item for item in missing)
    text = (destination / f"{report.slug}.md").read_text()
    assert "Rendered overview" in text and "{value}" not in text and "Rendered summary" not in text
    assert text.startswith("> **Partial preview, not a finished report.** Not yet produced: ")  # says so in the file
    assert "summary" in text.splitlines()[0]


def test_a_partial_export_lists_unwritten_required_files_in_one_line(executed, report, tmp_path):
    nb = nbformat.read(executed, as_version=4)
    nb.cells = [c for c in nb.cells if not any(o.get("data", {}).get(MIME, {}).get("kind") == "guide" for o in c.get("outputs", []))]
    missing = export_notebook(nb, tmp_path / "partial", report, partial=True)
    files = [item for item in missing if item.startswith("files not written")]
    assert len(files) == 1 and "data-and-methods.md" in files[0] and "data-and-methods.docx" in files[0]
    assert (tmp_path / "partial" / f"{report.slug}.md").read_text().splitlines()[0].endswith("the Data and Methods Guide.")
