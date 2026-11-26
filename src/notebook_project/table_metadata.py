"""Small, metadata-aware helpers for analyst-facing tabular exports.

The :class:`Table` object deliberately stays independent of pandas schema
libraries. It records the ordered columns that a table promises to publish,
checks a DataFrame against that promise, and renders the same column metadata
for documentation. Builders can create a ``Table`` next to the calculations
that produce their fields, so descriptions and derivations remain close to
their source.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, TextIO

import pandas as pd


@dataclass(frozen=True)
class Column:
    """Analyst-facing documentation for one published table column.

    Parameters
    ----------
    name:
        Exact DataFrame and output column name.
    description:
        Plain-language explanation of what the field means to an analyst.
    derivation:
        Optional explanation of how the value was derived, including relevant
        source field names.
    unit:
        Optional unit or rounding note, for example ``percent (0-100), one decimal``.
    """

    name: str
    description: str
    derivation: str = ""
    unit: str = ""


class Table:
    """Ordered column contract and documentation renderer for one table.

    A ``Table`` is intentionally lightweight. It does not own the DataFrame
    and does not alter pandas operations. A builder registers each published
    field with :meth:`add_column`, then passes the completed DataFrame to
    :meth:`to_csv` at the export boundary.
    """

    def __init__(self, name: str, description: str, artifact: str = ""):
        """Create a table contract with no registered columns.

        ``description`` states the table's grain; ``artifact`` is the optional
        path of the exported file, relative to the run directory.
        """
        self.name = name
        self.description = description
        self.artifact = artifact
        self.columns: "OrderedDict[str, Column]" = OrderedDict()

    def add_column(self, column: Column) -> "Table":
        """Register one output column, preserving insertion order.

        Returning ``self`` permits fluent construction while still allowing
        builders to add metadata immediately beside each calculation.
        """
        if not isinstance(column, Column):
            raise TypeError("add_column expects a Column instance")
        if column.name in self.columns:
            raise ValueError(f"{self.name}: duplicate column {column.name!r}")
        self.columns[column.name] = column
        return self

    @property
    def column_names(self) -> tuple[str, ...]:
        """Return the required output columns in spreadsheet order."""
        return tuple(self.columns)

    def validate(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Validate exact column names and order, then return ``frame``.

        Validation is deliberately strict: an undocumented column or a
        missing/reordered documented column is an export error rather than a
        warning. Value-level checks can be layered on later by the analysis.
        """
        actual = list(frame.columns)
        expected = list(self.column_names)
        if len(actual) != len(set(actual)):
            raise ValueError(f"{self.name}: DataFrame has duplicate column names")
        if actual != expected:
            raise ValueError(
                f"{self.name}: DataFrame columns do not match the table contract; "
                f"expected {expected}, got {actual}"
            )
        return frame

    def to_csv(self, frame: pd.DataFrame, *args: Any, **kwargs: Any) -> Any:
        """Validate ``frame`` and delegate all arguments to ``DataFrame.to_csv``.

        Pass ``sep="\\t"`` for a TSV export. The method intentionally keeps
        pandas' normal ``to_csv`` arguments available to callers.
        """
        self.validate(frame)
        return frame.to_csv(*args, **kwargs)

    def docs_to_output(
        self,
        output: TextIO | None = None,
        template: str = "* **{{column_name}}**: {{column_description}}",
    ) -> str:
        """Render column documentation and optionally write it to ``output``.

        The template may reference ``{{column_name}}``,
        ``{{column_description}}``, and ``{{column_derivation}}``. If an output
        stream is supplied, the rendered text is written there and is also
        returned.
        """
        rendered = []
        for column in self.columns.values():
            text = template.replace("{{column_name}}", f"`{column.name}`")
            text = text.replace("{{column_description}}", column.description)
            text = text.replace("{{column_derivation}}", column.derivation)
            rendered.append(text)
        text = "\n".join(rendered)
        if output is not None:
            output.write(text)
        return text

    def guide_markdown(self) -> str:
        """Render this contract as Data and Methods Guide Markdown.

        States the table name, grain and artifact path, then each column in
        export order with its description, unit/rounding and derivation. The
        text comes from the same metadata that :meth:`validate` enforces.
        """
        lines = [f"Table `{self.name}`: {self.description}"]
        if self.artifact:
            lines.append(f"Artifact: `{self.artifact}`.")
        lines.append("")
        for column in self.columns.values():
            text = f"* **`{column.name}`**: {column.description}"
            if column.unit:
                text += f" Unit: {column.unit}."
            if column.derivation:
                text += f" Derivation: {column.derivation}"
            lines.append(text)
        return "\n".join(lines)
