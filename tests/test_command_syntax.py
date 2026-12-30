"""What a person types: the commands and options of the groups in `commands.py`."""
from pathlib import Path

from civic_notebook_tools.commands.describe import describe

from notebook_project.commands import COMMANDS

EXPECTED = Path(__file__).parent / "expected_commands.txt"


def test_the_commands_and_options_are_the_expected_ones():
    """A change, here or in the library, changes what you type: review it, then edit the expected file."""
    assert describe(COMMANDS.parser(), "tool") == EXPECTED.read_text()
