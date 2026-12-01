"""Tests for report-independent guide export and Word formatting."""

import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from notebook_project import data_methods_export

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
WP = 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'
PIC = 'http://schemas.openxmlformats.org/drawingml/2006/picture'
DOCUMENT = f'''<w:document xmlns:w="{W}" xmlns:wp="{WP}" xmlns:pic="{PIC}">
<w:body><w:tbl><w:tr/><w:tr><w:trPr><w:cantSplit/></w:trPr></w:tr></w:tbl>
<wp:inline><wp:docPr descr="original description"/><pic:cNvPr descr="chart.png"/></wp:inline>
</w:body></w:document>'''


def write_docx(path):
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('word/document.xml', DOCUMENT)
        archive.writestr('other-part.xml', b'unchanged')


@pytest.mark.parametrize('report', ['Oakland County', 'Pax', 'Macomb County'])
def test_guide_exports_caller_title_and_filenames(tmp_path, monkeypatch, report):
    title = f'{report} Data and Methods Guide'
    stem = title.replace(' ', '_')
    markdown = f'# {title}\n\n## Methods\n\nSupporting data.\n\n'
    monkeypatch.setattr(data_methods_export.shutil, 'which', lambda _: '/test/pandoc')

    def convert(command, *, input, text, check):
        assert command[0] == '/test/pandoc'
        assert f'--metadata=title:{title}' in command
        assert input == '\n## Methods\n\nSupporting data.\n\n'
        assert text and check
        write_docx(Path(command[command.index('--output') + 1]))

    monkeypatch.setattr(data_methods_export.subprocess, 'run', convert)
    markdown_path, docx_path = data_methods_export.write_data_and_methods_guide(
        markdown, tmp_path / 'new-directory', title=title, stem=stem,
    )
    assert markdown_path.name == f'{stem}.md'
    assert markdown_path.read_text() == markdown.rstrip() + '\n'
    assert docx_path.name == f'{stem}.docx'
    with zipfile.ZipFile(docx_path) as archive:
        root = ET.fromstring(archive.read('word/document.xml'))
        for row in root.findall(f'.//{{{W}}}tr'):
            assert len(row.findall(f'{{{W}}}trPr/{{{W}}}cantSplit')) == 1
        # Guides do not acquire county-specific figure descriptions.
        assert root.find(f'.//{{{WP}}}docPr').get('descr') == 'original description'
        assert archive.read('other-part.xml') == b'unchanged'


def test_missing_pandoc_reports_the_requested_guide(tmp_path, monkeypatch):
    monkeypatch.setattr(data_methods_export.shutil, 'which', lambda _: None)
    with pytest.raises(RuntimeError, match='Pandoc is required to create Pax Guide'):
        data_methods_export.write_data_and_methods_guide(
            '# Pax Guide', tmp_path, title='Pax Guide', stem='pax',
        )
    assert not list(tmp_path.glob('*.md'))


def test_conversion_failure_is_not_silenced(tmp_path, monkeypatch):
    monkeypatch.setattr(data_methods_export.shutil, 'which', lambda _: '/test/pandoc')

    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, 'pandoc')

    monkeypatch.setattr(data_methods_export.subprocess, 'run', fail)
    with pytest.raises(subprocess.CalledProcessError):
        data_methods_export.write_data_and_methods_guide(
            '# Guide', tmp_path, title='Guide', stem='guide',
        )


def test_word_formatter_preserves_parts_and_applies_explicit_figure_descriptions(tmp_path):
    path = tmp_path / 'report.docx'
    write_docx(path)
    for _ in range(2):
        data_methods_export.finish_docx(path, figure_descriptions={'chart.png': 'Monthly requests'})
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read('word/document.xml'))
        assert root.find(f'.//{{{WP}}}docPr').get('descr') == 'Monthly requests'
        for row in root.findall(f'.//{{{W}}}tr'):
            assert len(row.findall(f'{{{W}}}trPr/{{{W}}}cantSplit')) == 1
        assert archive.read('other-part.xml') == b'unchanged'
    assert list(tmp_path.iterdir()) == [path]


def test_one_pandoc_call_serves_the_report_and_the_guide(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(data_methods_export.subprocess, 'run', lambda command, **kwargs: calls.append((command, kwargs)))
    data_methods_export.markdown_to_docx('/test/pandoc', 'text', tmp_path / 'report.docx', resource_path=tmp_path)
    data_methods_export.markdown_to_docx('/test/pandoc', 'text', tmp_path / 'guide.docx', title='A Guide')
    report, guide = (command for command, _ in calls)
    for command in (report, guide):  # alt text is never repeated as a caption
        assert command[:3] == ['/test/pandoc', '--from=markdown-implicit_figures', '--to=docx']
    assert f'--resource-path={tmp_path}' in report and not any(a.startswith('--metadata') for a in report)
    assert '--metadata=title:A Guide' in guide and not any(a.startswith('--resource-path') for a in guide)
    assert all(kwargs == {'input': 'text', 'text': True, 'check': True} for _, kwargs in calls)
