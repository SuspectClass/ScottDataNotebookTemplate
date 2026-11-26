"""The published table contract must match both exports and documentation."""

from io import StringIO

import pandas as pd
import pytest

from notebook_project.table_metadata import Column, Table


def make_table() -> Table:
    return (
        Table("requests", "One row per request.")
        .add_column(Column("request_id", "Request identifier.", "From source coordinates."))
        .add_column(Column("month", "Preparation month.", "From `detainer_prepare_date`."))
    )


def test_column_values_and_registration_order():
    plain = Column("source_name", "Recorded source name.")
    assert (plain.name, plain.description, plain.derivation) == (
        "source_name", "Recorded source name.", ""
    )

    table = make_table()
    assert table.name == "requests"
    assert table.description == "One row per request."
    assert table.column_names == ("request_id", "month")
    assert list(table.columns.values()) == [
        Column("request_id", "Request identifier.", "From source coordinates."),
        Column("month", "Preparation month.", "From `detainer_prepare_date`."),
    ]


def test_registration_rejects_duplicates_and_non_columns():
    table = make_table()
    with pytest.raises(ValueError, match="duplicate column.*month"):
        table.add_column(Column("month", "Different meaning."))
    with pytest.raises(TypeError, match="Column instance"):
        table.add_column("undocumented")  # type: ignore[arg-type]
    assert table.column_names == ("request_id", "month")


def test_validation_requires_exact_columns_and_order():
    table = make_table()
    frame = pd.DataFrame({"request_id": ["a"], "month": ["2026-01"]})
    assert table.validate(frame) is frame

    for changed in (
        frame.assign(unexpected=1),
        frame.drop(columns="month"),
        frame[["month", "request_id"]],
    ):
        with pytest.raises(ValueError, match="columns do not match"):
            table.validate(changed)

    duplicate_names = pd.DataFrame([["a", "b"]], columns=["request_id", "request_id"])
    with pytest.raises(ValueError, match="duplicate column names"):
        table.validate(duplicate_names)


def test_to_csv_validates_and_passes_pandas_arguments():
    table = make_table()
    frame = pd.DataFrame({"request_id": ["a"], "month": ["2026-01"]})
    output = StringIO()
    result = table.to_csv(frame, output, sep="\t", index=False, header=False)
    assert result is None
    assert output.getvalue() == "a\t2026-01\n"

    with pytest.raises(ValueError, match="columns do not match"):
        table.to_csv(frame.assign(unexpected=1), StringIO(), sep="\t", index=False)


def test_docs_templates_include_description_derivation_and_stream_output():
    table = make_table()
    template = "* **{{column_name}}** — {{column_description}} Source: {{column_derivation}}"
    expected = (
        "* **`request_id`** — Request identifier. Source: From source coordinates.\n"
        "* **`month`** — Preparation month. Source: From `detainer_prepare_date`."
    )
    output = StringIO()
    assert table.docs_to_output(output, template=template) == expected
    assert output.getvalue() == expected
    assert table.docs_to_output() == (
        "* **`request_id`**: Request identifier.\n"
        "* **`month`**: Preparation month."
    )


def test_guide_markdown_states_grain_artifact_units_and_derivations():
    table = Table("rates", "One row per group.", "tables/rates.tsv").add_column(
        Column("Rate (%)", "Share that participated.", "100 × a / b.", "percent, one decimal")
    )
    assert table.guide_markdown() == (
        "Table `rates`: One row per group.\n"
        "Artifact: `tables/rates.tsv`.\n\n"
        "* **`Rate (%)`**: Share that participated. Unit: percent, one decimal. "
        "Derivation: 100 × a / b."
    )
    assert Table("t", "Grain.").add_column(Column("a", "A.")).guide_markdown() == (
        "Table `t`: Grain.\n\n* **`a`**: A."
    )


def test_export_escapes_delimiters_quotes_and_newlines():
    table = Table("t", "g").add_column(Column("a", "A")).add_column(Column("b", "B"))
    frame = pd.DataFrame({"a": ["x\ty", 'say "hi"'], "b": ["line1\nline2", "a|b"]})
    output = StringIO()
    table.to_csv(frame, output, sep="\t", index=False)
    back = pd.read_csv(StringIO(output.getvalue()), sep="\t", dtype=str)
    assert back.equals(frame)


def test_display_table_rejects_drift_before_emitting(monkeypatch):
    from notebook_project.report_display import ReportDisplay

    payloads = []
    monkeypatch.setattr("notebook_project.report_display.emit", lambda p, **k: payloads.append(p))
    table = make_table()
    good = pd.DataFrame({"request_id": ["a"], "month": ["2026-01"]})
    display = ReportDisplay()
    display.display_table(good, "Good", "good", table)
    emitted = len(payloads)
    for bad in (good.assign(extra=1), good.drop(columns="month"), good[["month", "request_id"]]):
        with pytest.raises(ValueError, match="columns do not match"):
            display.display_table(bad, "Bad", "bad", table)
    assert len(payloads) == emitted


def test_example_notebook_guide_comes_from_the_export_contract():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "notebooks" / "example_report.py").read_text()
    assert "election_table.guide_markdown()" in source
    assert "precinct_table.guide_markdown()" in source
    assert "display_table(election_display, \"Participation by election\", \"election_summary\", election_table)" in source
