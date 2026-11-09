#!/usr/bin/env python3
"""Configure a cloned notebook project using only the Python standard library."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', help='Project name; prompted when omitted')
    parser.add_argument('--no-install', action='store_true', help='Configure files only; defer environment and hook installation')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    state = root / '.project-setup.json'
    if state.exists():
        print('This clone is already configured. See README.md for normal usage.')
        return 0
    if sys.version_info[:2] != (3, 13):
        parser.error('Run this script with Python 3.13: python3.13 scripts/setup_project.py')
    if not args.no_install:
        for executable in ('poetry', 'pandoc', 'git'):
            if not shutil.which(executable):
                parser.error(f'Install {executable} first, then rerun this command. See README.md prerequisites.')
    name = (args.name or input(f'Project name [{root.name}]: ') or root.name).strip()
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    if not slug or not slug[0].isalpha():
        parser.error('Use a project name beginning with a letter.')
    pyproject = root / 'pyproject.toml'
    original = pyproject.read_text()
    updated, count = re.subn(r'(?m)^name = "[^"]+"$', f'name = "{slug}"', original, count=1)
    if count != 1:
        parser.error('Could not locate the distribution name in pyproject.toml.')
    # Keep the generic helper package, CLI, example notebook, and report ID stable.
    # These are reusable infrastructure, not a list of names users must replace.
    pyproject.write_text(updated)
    readme = root / 'README.md'
    text = readme.read_text()
    readme.write_text('# ' + name.replace('\n', ' ') + '\n' + text.split('\n', 1)[1])
    agents = root / 'AGENTS.md'
    text = agents.read_text()
    marker = '<!-- PROJECT CONTEXT: update this section when adapting the repository. -->'
    if marker in text:
        text = re.sub(r'(?m)^Project: .*\n', '', text)
        agents.write_text(text.replace(marker, marker + f'\nProject: {name.replace(chr(10), " ")}.', 1))
    if not args.no_install:
        commands = [
            ['poetry', 'config', 'virtualenvs.in-project', 'true', '--local'],
            ['poetry', 'env', 'use', sys.executable],
            ['poetry', 'sync', '--with', 'notebook,dev'],
            ['poetry', 'run', 'poe', 'enable-hooks'],
            ['poetry', 'run', 'poe', 'materialize'],
        ]
        for command in commands:
            # Materialization protects an existing local notebook on retries.
            if command[-1] == 'materialize' and (root / 'notebooks/example_report.ipynb').exists():
                continue
            print('Running:', ' '.join(command), flush=True)
            subprocess.run(command, cwd=root, check=True)
    state.write_text(json.dumps({'name': name, 'distribution': slug, 'environment_installed': not args.no_install}, indent=2) + '\n')
    print(f'Configured {name}.')
    print('Next: poetry run poe execute (generate the sample report)')
    print('      poetry run poe notebook (open and edit the sample)')
    if args.no_install:
        print('Install the environment using the manual setup steps in README.md first.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as error:
        print('Setup stopped. Fix the command error above and rerun this script.', file=sys.stderr)
        raise SystemExit(error.returncode)
