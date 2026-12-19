#!/bin/sh
# Reproduces a published run from nothing. Usage, as printed by `poe publications push`:
#
#   curl -fsSL 'https://raw.githubusercontent.com/SuspectClass/ScottDataNotebookTemplate/<ref>/scripts/bootstrap.sh' \
#       | sh -s -- <ref> '<publication>' [--into FOLDER] [--no-run]
#
# This only checks that Python is installed, fetches scripts/bootstrap.py at <ref> (a tag or commit of
# SuspectClass/ScottDataNotebookTemplate) and runs it with the rest of the arguments. Read that file first if you like:
#   https://github.com/SuspectClass/ScottDataNotebookTemplate/blob/<ref>/scripts/bootstrap.py
# IF YOU CHANGE THIS FILE OR bootstrap.py: published guides name this script by tag (reproduce-v1; see
# GUIDE_REPRODUCE_REF in notebooks/example_report.py). Make the next tag (reproduce-v2), point the constant at it,
# and do not move a tag a published guide uses. Readers of old guides keep the script they were published with.
set -eu

REPOSITORY="SuspectClass/ScottDataNotebookTemplate"
HELP="https://github.com/$REPOSITORY/blob/main/README.md#prerequisites"
RAW="https://raw.githubusercontent.com/$REPOSITORY"

if [ "$#" -lt 2 ]; then
    echo "usage: sh -s -- <tag or commit> <publication> [--into FOLDER] [--no-run]" >&2
    exit 2
fi
ref=$1
shift

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    echo "error: Python 3.9 or newer is needed to run this, and it was not found." >&2
    echo "How to install it, and the other tools this needs: $HELP" >&2
    exit 1
fi

folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
url="$RAW/$ref/scripts/bootstrap.py"
if ! curl -fsSL "$url" -o "$folder/bootstrap.py"; then
    echo "error: could not download $url" >&2
    echo "Check the tag or commit, and that the repository is public." >&2
    exit 1
fi

# Run with the terminal as input (when there is one): this script itself arrives on stdin, so the Python
# must not read it, and git or poetry may need to ask something.
# (A subshell, so that a missing terminal is only a failed test: where `sh` is dash, a failed redirection on `:`
# ends the whole script, silently.)
if (: </dev/tty) 2>/dev/null; then
    python3 "$folder/bootstrap.py" "$@" </dev/tty
else
    python3 "$folder/bootstrap.py" "$@" </dev/null
fi
