"""This project's interactive report session: `civic_notebook_tools.export`'s, with this project's registry.

A notebook creates one in a setup cell and ends with `session.export(...)`, or `session.write(...)` in an
automated run. To change the files a report is written as, override `export_documents` here.
"""
from civic_notebook_tools.export import interactive_report

from .config import Registry


class InteractiveReport(interactive_report.InteractiveReport):
    registry_class = Registry
