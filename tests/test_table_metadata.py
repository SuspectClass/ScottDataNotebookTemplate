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
