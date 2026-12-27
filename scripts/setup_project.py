#!/usr/bin/env python3
"""Configure a cloned notebook project using only the Python standard library."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


TEMPLATE_REPOSITORY = 'SuspectClass/ScottDataNotebookTemplate'
# The files that name the repository the one-line "reproduce from nothing" command fetches its script from.
HOSTED_FILES = ('scripts/bootstrap.sh', 'scripts/bootstrap.py', 'src/notebook_project/storage/bootstrap.py')


def git_output(root, *args):
    try:
        result = subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip() or None


def write_vendored_features(root):
    """Record that every template feature in docs/FEATURES.md came from this clone's template commit."""
    target = root / 'docs/VENDORED_FEATURES.md'
    features = root / 'docs/FEATURES.md'
    if target.exists() or not features.is_file():
        return
    ids = re.findall(r'(?m)^\| `([a-z][a-z-]*)` \|', features.read_text())
    commit = git_output(root, 'rev-parse', 'HEAD') or 'unknown'
    remote = git_output(root, 'remote', 'get-url', 'origin') or '<template repository URL>'
    dirty = commit != 'unknown' and git_output(root, 'status', '--porcelain')
    rows = '\n'.join(f'| {name} | {commit} | {date.today().isoformat()} | none |' for name in ids)
    note = '\nThe clone was not a clean checkout when this was written; local changes are not recorded below.\n' if dirty else ''
    target.write_text(
        '# Vendored template features\n\n'
        f'Template: {remote}\n'
        "Features are described in the template's docs/FEATURES.md. Update a row whenever a\n"
        'feature is copied or updated from the template; list local edits to its files.\n'
        f'{note}\n'
        '| Feature ID | Template commit | Updated | Local changes |\n'
        '| --- | --- | --- | --- |\n'
        f'{rows}\n'
    )


def github_repository(url):
    """OWNER/NAME for a GitHub remote URL (https or ssh), else None."""
    match = re.fullmatch(r'(?:https://|git@|ssh://git@)github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?', url or '')
    return match.group(1) if match else None


def adopt_repository(root, repository):
    """Make the hosted reproduce scripts name this project's repository instead of the template's."""
    for name in HOSTED_FILES:
        path = root / name
        if path.is_file():
            path.write_text(path.read_text().replace(TEMPLATE_REPOSITORY, repository))


def adopt_project_files(root, name):
    """A clone's README.md and AGENTS.md come from the template's *.project.md files.

    The template's own README.md and AGENTS.md describe maintaining the template and are
    replaced. A rerun after an interrupted setup finds the .project.md files already moved
    and leaves the adopted files alone.
    """
    readme = root / 'README.project.md'
    if readme.is_file():
        text = readme.read_text()
        (root / 'README.md').write_text('# ' + name + '\n' + text.split('\n', 1)[1])
        readme.unlink()
    agents = root / 'AGENTS.project.md'
    if agents.is_file():
        text = agents.read_text()
        (root / 'AGENTS.md').write_text(re.sub(r'(?m)^Project: .*$', f'Project: {name}.', text, count=1))
        agents.unlink()


def remove_template_tests(root):
    """Delete tests/template/: tests of the template itself (like this script) mean nothing in a project.

    The Poe tasks that run them go too: the lines of pyproject.toml marked "# template only".
    """
    shutil.rmtree(root / 'tests' / 'template', ignore_errors=True)
    pyproject = root / 'pyproject.toml'
    pyproject.write_text(re.sub(r'(?m)^.*# template only\n', '', pyproject.read_text()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', help='Project name; prompted when omitted')
    parser.add_argument('--repository', metavar='OWNER/NAME',
                        help="The project's GitHub repository, which the one-line reproduce command fetches its "
                             "script from; default: the origin remote")
    parser.add_argument('--no-install', action='store_true', help='Configure files only; defer environment and hook installation')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    state = root / '.project-setup.json'
    if state.exists():
        print('This clone is already configured. See README.md for normal usage.')
        return 0
    if ' ' in str(root):
        parser.error(f'The clone is in a path with a space ({root}). Python console scripts '
                     'cannot run from there; move the clone to a path without spaces and rerun.')
    if sys.version_info < (3, 11):
        parser.error('Python 3.11 or newer is required; run this script with a newer python3.')
    if not args.no_install:
        for executable in ('poetry', 'pandoc', 'git'):
            if not shutil.which(executable):
                parser.error(f'Install {executable} first, then rerun this command. See README.md prerequisites.')
    name = (args.name or input(f'Project name [{root.name}]: ') or root.name).strip()
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    if not slug or not slug[0].isalpha():
        parser.error('Use a project name beginning with a letter.')
    write_vendored_features(root)  # before setup edits, so the checkout state is the template's
    pyproject = root / 'pyproject.toml'
    original = pyproject.read_text()
    updated, count = re.subn(r'(?m)^name = "[^"]+"$', f'name = "{slug}"', original, count=1)
    if count != 1:
        parser.error('Could not locate the distribution name in pyproject.toml.')
    # Keep the generic helper package, CLI, example notebook, and report ID stable.
    # These are reusable infrastructure, not a list of names users must replace.
    pyproject.write_text(updated)
    adopt_project_files(root, name.replace('\n', ' '))
    repository = args.repository or github_repository(git_output(root, 'remote', 'get-url', 'origin'))
    if repository and repository != TEMPLATE_REPOSITORY:
        adopt_repository(root, repository)
    remove_template_tests(root)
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
    if repository and repository != TEMPLATE_REPOSITORY:
        print(f'The reproduce scripts now fetch from github.com/{repository}. Once it is pushed, create the tag the')
        print('guide uses: git tag reproduce-v1 && git push origin reproduce-v1')
    else:
        print('No GitHub origin of its own was found, so the reproduce scripts still name the template. Set the')
        print('repository (see "Reproduce a run" in README.md), or rerun with --repository OWNER/NAME on a new clone.')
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
