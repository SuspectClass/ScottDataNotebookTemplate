"""Copied-runner integration boundaries and snapshot CLI, without kernels."""
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
import inspect

import nbformat
import pytest
from PIL import Image, PngImagePlugin

from notebook_project.input_files import InputFiles
from notebook_project.snapshot_adapter import SnapshotAdapter
from notebook_project.snapshot_cli import main
from notebook_project.baseline_runner import BaselineRunner
from notebook_project.config import Report, load_reports, effective_parameters

CONFIG = '''[reports.example]
source = "notebooks/example.py"
slug = "example"
title = "Example"
input_root = "inputs"
required_templates = []
'''
# A variant of the report is another report that shares the notebook and sets a parameter.
VARIANT = CONFIG.replace('example', 'earlier').replace('notebooks/earlier.py', 'notebooks/example.py') + 'parameters = { VALUE = 41 }\n'


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/reports.toml').write_text(CONFIG + '\n' + VARIANT)
    (tmp_path / 'inputs').mkdir()
    (tmp_path / 'inputs/data.csv').write_text('id\n001\n')
    (tmp_path / 'notebooks').mkdir()
    (tmp_path / 'notebooks/example.py').write_text('# %% tags=["parameters"]\nVALUE = 40\n')
    (tmp_path / 'poetry.lock').write_text('fixture lock')
    def execute(source, destination, *, parameters, **kwargs):
        with (tmp_path / 'executions.jsonl').open('a') as log:  # what the capture ran with
            log.write(json.dumps({'cwd': kwargs.get('cwd'), 'source': str(source), 'parameters': parameters,
                                  'jupyter_path': os.environ.get('JUPYTER_PATH'),
                                  'timeout': kwargs.get('execution_timeout'), 'progress': kwargs.get('progress_bar')}) + '\n')
        InputFiles(parameters['INPUT_ROOT'], parameters['OUTPUT_ROOT']).files(*READS)  # what the real notebook does
        notebook = nbformat.read(source, as_version=4)
        notebook.metadata.papermill = {'parameters': parameters}
        for cell in notebook.cells:
            if cell.cell_type == 'code':
                cell.execution_count = 1
        nbformat.write(notebook, destination)
    def export(adapter, executed, mirror):
        value = nbformat.read(executed, as_version=4).metadata.papermill.parameters.VALUE
        report = next(r for r in adapter.reports if executed.stem == r.id)
        dest = adapter.exports_directory(mirror)
        (dest/'media').mkdir(parents=True)
        (dest/'tables').mkdir()
        (dest/f'{report.slug}.md').write_text(f'# Participants\nCount: {value}\n')
        (dest/'tables/counts.tsv').write_text(f'Count\n{value}\n42\n')
        Image.new('RGBA',(3,3),'white').save(dest/'media/plot.png')
        with zipfile.ZipFile(dest/f'{report.slug}.docx','w') as archive:
            archive.writestr('word/document.xml','<document>count</document>')
            archive.writestr('docProps/core.xml','<date>now</date>')
    monkeypatch.setattr('notebook_project.baseline_runner.pm.execute_notebook', execute)
    monkeypatch.setattr('notebook_project.seal.require_locked_environment', lambda root: None)  # the fixture's lock is a placeholder
    monkeypatch.setattr(SnapshotAdapter, 'export_report', export)
    return tmp_path


READS=['data.csv']  # what the fixture's notebook reads; a test changes it to read something else


def capture(root, name='first', **selection):
    adapter=SnapshotAdapter(root, **selection)
    destination=root/'.snapshots'/name
    adapter.capture(destination,adapter.default_kernel_name)
    return adapter,destination


def refresh(path):
    data=json.loads((path/'manifest.json').read_text())
    for label,record in data['runs'].items():
        record['artifact_sha256']={p.relative_to(path/label).as_posix(): SnapshotAdapter.sha256(None,p) for p in (path/label).rglob('*') if p.is_file()}
    (path/'manifest.json').write_text(json.dumps(data))


def test_core_is_copied_and_inherited():
    for method in ('capture','execute_run','accept','repeat','cleanup','_review_files','_review_diff','_image_compare_html'):
        assert getattr(SnapshotAdapter,method) is getattr(BaselineRunner,method)
    assert 'self.execute_run(label, kernel_name, temp_root)' in inspect.getsource(BaselineRunner.capture)


def test_run_mode_runs_one_mode_in_a_workspace_and_returns_what_it_left(project, tmp_path):
    adapter=SnapshotAdapter(project)
    workspace=tmp_path/'scratch'
    workspace.mkdir()
    adapter.prepare_kernel(workspace/'jupyter')
    assert (workspace/'jupyter/kernels'/adapter.default_kernel_name/'kernel.json').is_file()
    ran=adapter.execute_run('earlier/default',adapter.default_kernel_name,workspace)
    assert [name for name,_ in ran.executed]==['earlier.ipynb'] and ran.executed[0][1].is_file()
    assert ran.exports.is_relative_to(workspace) and (ran.exports/'earlier.md').is_file()
    assert 'Count: 41' in (ran.exports/'earlier.md').read_text()  # the report's own parameters
    assert not (project/'.snapshots').exists()  # nothing was captured


def test_a_run_whose_exports_did_not_start_empty_is_refused(project, tmp_path, monkeypatch):
    adapter=SnapshotAdapter(project)
    workspace=tmp_path/'scratch'
    workspace.mkdir()
    adapter.prepare_kernel(workspace/'jupyter')
    real_mirror=SnapshotAdapter.make_mirror

    def stale_mirror(self, root):  # an adapter whose mirror is a copy of a project that already has exports
        mirror=real_mirror(self, root)
        exports=self.exports_directory(mirror)
        exports.mkdir(parents=True)
        (exports/'stale.tsv').write_text('left there by something else')
        return mirror

    monkeypatch.setattr(SnapshotAdapter,'make_mirror',stale_mirror)
    with pytest.raises(FileExistsError,match='must be empty before a run, but hold: stale.tsv'):
        adapter.execute_run('example/default',adapter.default_kernel_name,workspace)
    assert not list(workspace.glob('*-executed'))  # refused before any notebook ran


def test_finalize_exports_runs_once_the_report_is_exported_and_its_files_stay_in_the_exports(project, tmp_path, monkeypatch):
    seen=[]

    def finalize(self, label, exports):
        seen.append((label, sorted(p.name for p in exports.iterdir())))
        (exports/'record.json').write_text('{}')  # what an adapter adds to describe the run

    monkeypatch.setattr(SnapshotAdapter,'finalize_exports',finalize)
    adapter=SnapshotAdapter(project)
    workspace=tmp_path/'scratch'
    workspace.mkdir()
    adapter.prepare_kernel(workspace/'jupyter')
    ran=adapter.execute_run('example/default',adapter.default_kernel_name,workspace)
    assert seen==[('example/default',['example.docx','example.md','manifest.json','media','tables'])]  # the notebook's partial manifest is there
    assert (ran.exports/'record.json').is_file()


def test_the_notebooks_printed_output_is_shown_unless_a_run_turns_it_off(project, monkeypatch):
    adapter=SnapshotAdapter(project)
    assert adapter.execution_options(project)['log_output'] is True
    adapter.log_output=False
    assert adapter.execution_options(project)['log_output'] is False


def test_registry_and_defaults(project):
    report=load_reports(project)[0]
    assert effective_parameters(project,report)=={'VALUE':40}
    assert effective_parameters(project,load_reports(project)[1])=={'VALUE':41}
    adapter,run=capture(project)
    assert set(adapter.verify(run)['runs'])=={'example/default','earlier/default'}
    assert not (run/'preserved').exists()  # only config and lockfile are kept; inputs and code are hashes
    assert sorted(p.relative_to(run/'project').as_posix() for p in (run/'project').rglob('*') if p.is_file())==['config/reports.toml','poetry.lock']
    assert json.loads((run/'manifest.json').read_text())['inputs']=={'inputs/data.csv':SnapshotAdapter.sha256(None,project/'inputs/data.csv')}
    manifest=json.loads((run/'manifest.json').read_text())
    assert 'code_hashes' not in manifest and set(manifest['saved_files'])=={'config/reports.toml','poetry.lock'}
    # A historical snapshot keeps its contract after the active registry changes.
    (project/'config/reports.toml').write_text(CONFIG.replace('VALUE = 40','VALUE = 99'))
    assert adapter.verify(run)['verified']


def test_adding_report_requires_only_registration_and_notebook(project):
    second=CONFIG.replace('example','second')
    (project/'config/reports.toml').write_text(CONFIG+'\n'+VARIANT+'\n'+second)
    shutil.copyfile(project/'notebooks/example.py',project/'notebooks/second.py')
    adapter,run=capture(project)
    assert set(adapter.verify(run)['runs'])=={'example/default','earlier/default','second/default'}


def test_selection_and_invalid_configuration(project):
    adapter,run=capture(project,report='example')
    assert list(adapter.verify(run)['runs'])==['example/default']
    with pytest.raises(TypeError):
        SnapshotAdapter(project,mode='default')  # modes are retired
    with pytest.raises(ValueError):
        SnapshotAdapter(project,report='missing')
    (project/'config/reports.toml').write_text(CONFIG+'\n'+VARIANT.replace('VALUE = 41','TYPO = 41'))
    with pytest.raises(ValueError):
        SnapshotAdapter(project)


def test_a_capture_made_when_reports_had_modes_still_loads(project):
    adapter,run=capture(project,report='example')
    data=json.loads((run/'manifest.json').read_text())
    assert data['selection']=={'report':'example'}
    data['selection']['mode']=None  # as older captures recorded it
    (run/'manifest.json').write_text(json.dumps(data))
    assert list(adapter.verify(run)['runs'])==['example/default']
    assert adapter.saved_adapter(run/'project',data).selected_report=='example'


def test_operating_system_files_in_the_exports_do_not_stop_a_run_or_a_verification(project, tmp_path, monkeypatch):
    adapter=SnapshotAdapter(project)
    workspace=tmp_path/'scratch'
    workspace.mkdir()
    adapter.prepare_kernel(workspace/'jupyter')
    real_mirror=SnapshotAdapter.make_mirror

    def mirror_with_a_sidecar(self, root):
        mirror=real_mirror(self, root)
        exports=self.exports_directory(mirror)
        exports.mkdir(parents=True)
        (exports/'._stale.tsv').write_bytes(b'\xb0')  # what macOS leaves beside a copied file on a FAT volume
        return mirror

    with monkeypatch.context() as patched:
        patched.setattr(SnapshotAdapter,'make_mirror',mirror_with_a_sidecar)
        ran=adapter.execute_run('example/default',adapter.default_kernel_name,workspace)  # not refused as "not empty"
    assert (ran.exports/'example.md').is_file()
    adapter,run=capture(project)
    (run/'example/default/exports/._example.md').write_bytes(b'\xb0')
    (run/'example/default/exports/.DS_Store').write_text('junk')
    assert adapter.verify(run)['runs']  # the folder still matches what was captured


def test_a_capture_that_recorded_an_operating_system_file_still_verifies(project):
    adapter,run=capture(project)
    record=json.loads((run/'manifest.json').read_text())
    record['runs']['example/default']['artifact_sha256']['exports/.DS_Store']='0'*64  # captured before the list
    (run/'manifest.json').write_text(json.dumps(record))
    assert adapter.verify(run)['runs']


@pytest.mark.parametrize('fault',['source','artifact','notebook','missing','parameter','error'])
def test_verification_rejects_corruption(project,fault):
    adapter,run=capture(project)
    if fault=='source':
        (run/'project/config/reports.toml').write_text('changed')
    elif fault=='artifact':
        (run/'example/default/exports/example.md').write_text('changed')
    elif fault=='missing':
        (run/'example/default/notebooks/example.ipynb').unlink()
    else:
        # The variant's VALUE comes from the registry, which a capture keeps; the default's
        # comes from the notebook, which it does not, so only the registry's can be checked.
        report='earlier' if fault=='parameter' else 'example'
        path=run/report/'default/notebooks'/f'{report}.ipynb'
        nb=nbformat.read(path,as_version=4)
        if fault=='notebook':
            nb.cells[0].execution_count=None
        elif fault=='parameter':
            nb.metadata.papermill.parameters.VALUE=0  # the registry says 41
        else:
            nb.cells[0].outputs=[nbformat.v4.new_output('error',ename='Bad',evalue='bad',traceback=[])]
        nbformat.write(nb,path)
        refresh(run)
    with pytest.raises((ValueError,RuntimeError,OSError)):
        adapter.verify(run)


def test_capture_immutable_and_failure_preserved(project,monkeypatch):
    adapter,run=capture(project)
    with pytest.raises(FileExistsError):
        adapter.capture(run,adapter.default_kernel_name)
    def fail(*args,**kwargs):
        raise RuntimeError('intentional kernel failure')
    monkeypatch.setattr('notebook_project.baseline_runner.pm.execute_notebook',fail)
    failed=project/'.snapshots/failed'
    with pytest.raises(RuntimeError):
        adapter.capture(failed,adapter.default_kernel_name)
    assert not failed.exists()
    assert list((project/'.snapshots').glob('.snapshot-work-*'))


def test_compare_real_capture_mutations_and_normalization(project):
    adapter,a=capture(project)
    _,b=capture(project,'second')
    assert adapter.compare(a,b)['equal']
    original={str(p.relative_to(a)):adapter.sha256(p) for p in a.rglob('*') if p.is_file()}
    for suffix in ('.md','.tsv','.png','.docx'):
        trial=project/f'trial-{suffix[1:]}'
        shutil.copytree(b,trial)
        path=next((trial/'example/default/exports').rglob('*'+suffix))
        if suffix=='.png':
            Image.new('RGBA',(3,3),'red').save(path)
        elif suffix=='.docx':
            with zipfile.ZipFile(path,'a') as z:
                z.writestr('word/new-style.xml','<style>changed</style>')
        else:
            path.write_text(path.read_text()+('43\n' if suffix=='.tsv' else '\n43\n'))
        refresh(trial)
        assert not adapter.compare(a,trial)['equal']
    assert original=={str(p.relative_to(a)):adapter.sha256(p) for p in a.rglob('*') if p.is_file()}
    png=b/'example/default/exports/media/plot.png'
    meta=PngImagePlugin.PngInfo();meta.add_text('metadata','only')
    Image.new('RGBA',(3,3),'white').save(png,pnginfo=meta)
    refresh(b)
    assert adapter.compare(a,b)['equal']


def test_added_removed_and_changed_previews(project):
    adapter,a=capture(project)
    _,b=capture(project,'second')
    left=a/'example/default/exports';right=b/'example/default/exports'
    (right/'added.md').write_text('ADDED_PREVIEW <script>bad()</script>')
    (left/'removed.md').write_text('REMOVED_PREVIEW')
    Image.new('RGBA',(3,3),'red').save(right/'new.png')
    Image.new('RGBA',(3,3),'blue').save(left/'gone.png')
    (right/'example.md').write_text('CHANGED_PREVIEW')
    refresh(a);refresh(b)
    output=b/'review.html'
    result=adapter.html_report(a,b,output)
    text=output.read_text()
    assert result['added']==2 and result['removed']==2 and result['changed']==1
    assert all(x in text for x in ['ADDED_PREVIEW','REMOVED_PREVIEW','CHANGED_PREVIEW','Candidate only','Baseline only','Baseline → Candidate'])
    assert '<script>bad()</script>' not in text
    assert text.count('data:image/png;base64,')==2
    assert '/dev/null' in text and '.removed .badge' in text and '.added .badge' in text


def test_cli_help_defaults_and_optional_paths(project,capsys):
    prefix=['--project-root',str(project)]
    assert main(['help'])==0
    assert main(['help','compare'])==0
    with pytest.raises(SystemExit) as exc:
        main(prefix+['compare','only-one'])
    assert exc.value.code==2
    assert main(prefix+['verify'])==2
    assert main(prefix+['capture'])==0
    assert (project/'.snapshots/latest').is_symlink()
    assert main(prefix+['verify'])==0
    assert main(prefix+['accept'])==0
    accepted=(project/'.snapshots/accepted').resolve()
    sealed = {str(p.relative_to(accepted)): SnapshotAdapter.sha256(None, p) for p in accepted.rglob('*') if p.is_file()}
    assert main(prefix+['verify','latest']) == 0
    assert main(prefix+['compare']) == 0  # latest and accepted may refer to the same snapshot.
    assert sealed == {str(p.relative_to(accepted)): SnapshotAdapter.sha256(None, p) for p in accepted.rglob('*') if p.is_file()}
    assert main(prefix+['repeat','custom-run'])==0
    assert accepted==(project/'.snapshots/accepted').resolve()
    assert (project/'custom-run/review.html').exists()
    assert (project/'.snapshots/latest').resolve()==project/'custom-run'
    assert main(prefix+['compare'])==0
    assert main(prefix+['capture','custom-run'])==2
    assert main(prefix+['cleanup'])==0
    assert accepted.exists()
    with pytest.raises(SystemExit) as exc:
        main(prefix+['self-test'])
    assert exc.value.code == 2
    capsys.readouterr()


def test_cleanup_removes_a_corrupt_capture_like_any_other(project):
    adapter,first=capture(project)
    _,second=capture(project,'second')
    (second/'synthetic-placeholder').write_text('Not an export, retained diagnostic')
    (second/'example/default/exports/example.md').write_text('corrupt')
    os.utime(first/'manifest.json',(1_000_000,1_000_000))
    os.utime(second/'manifest.json',(2_000_000,2_000_000))
    result=adapter.cleanup(dry_run=False,keep=1)
    assert result['removed']==[str(first)] and second.exists()


def test_docx_added_and_removed_have_text_previews(project):
    adapter,a=capture(project)
    _,b=capture(project,'second')
    shutil.copyfile(a/'example/default/exports/example.docx',a/'example/default/exports/removed.docx')
    shutil.copyfile(b/'example/default/exports/example.docx',b/'example/default/exports/added.docx')
    refresh(a);refresh(b)
    result=adapter.html_report(a,b,b/'review.html')
    text=(b/'review.html').read_text()
    assert result['added']==1 and result['removed']==1
    assert '+count' in text and '-count' in text


def test_persisted_comparison_policy(project):
    registry=project/'config/reports.toml'
    registry.write_text(CONFIG+'\n[snapshot]\ntsv="unordered"\npng="pixels"\n')
    adapter,a=capture(project)
    _,b=capture(project,'second')
    table=b/'example/default/exports/tables/counts.tsv'
    table.write_text('Count\n42\n40\n')
    refresh(b)
    assert adapter.compare(a,b)['equal']
    registry.write_text(CONFIG+'\n[snapshot]\ntsv="ordered"\npng="pixels"\n')
    _,c=capture(project,'third')
    result=adapter.compare(a,c)
    assert not result['equal'] and 'Comparison policy differs' in result['differences']
    # New active settings must not reinterpret the two old captures.
    assert SnapshotAdapter(project).compare(a,b)['equal']


def test_default_alias_not_moved_by_failed_capture(project,monkeypatch):
    prefix=['--project-root',str(project)]
    assert main(prefix+['capture'])==0
    latest=(project/'.snapshots/latest').resolve()
    def fail(*args,**kwargs):
        raise RuntimeError('intentional failure')
    monkeypatch.setattr('notebook_project.baseline_runner.pm.execute_notebook',fail)
    assert main(prefix+['capture'])==2
    assert (project/'.snapshots/latest').resolve()==latest
    assert not (project/'.snapshots/accepted').exists()


def test_operation_lock_prevents_mutations(project):
    storage=project/'.snapshots'
    storage.mkdir()
    (storage/'.operation-lock').mkdir()
    assert main(['--project-root',str(project),'capture'])==2
    assert main(['--project-root',str(project),'cleanup','--apply'])==2
    assert list(storage.iterdir())==[storage/'.operation-lock']


def test_provenance_is_separate_from_results(project):
    adapter,a=capture(project)
    (project/'inputs/data.csv').write_text('id\n002\n')
    _,b=capture(project,'second')
    result=adapter.compare(a,b)
    assert result['equal'] and not result['provenance_equal']
    assert 'inputs' in result['provenance']


def test_unreadable_document_rejected_even_with_updated_hash(project):
    adapter,a=capture(project)
    (a/'example/default/exports/example.docx').write_bytes(b'broken document')
    refresh(a)
    with pytest.raises(ValueError,match='Unreadable'):
        adapter.verify(a)


# --- Package (ZIP/Office) comparison -------------------------------------------------

DC = '{http://purl.org/dc/terms/}'
CORE = ('<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">'
        '<dc:title>{title}</dc:title><dcterms:created>{created}</dcterms:created>'
        '<dcterms:modified>{modified}</dcterms:modified></cp:coreProperties>')


def package(path, members):
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in members:
            archive.writestr(name, data)
    return path


def core(title='T', created='2026-01-01', modified='2026-01-02'):
    return CORE.format(title=title, created=created, modified=modified)


def changes(tmp_path, left, right, ignored=None):
    from notebook_project.baseline_runner import IGNORED_ZIP_XML_FIELDS, _zip_changes
    a = package(tmp_path / 'a.pkg', left)
    b = package(tmp_path / 'b.pkg', right)
    return _zip_changes(a, b, IGNORED_ZIP_XML_FIELDS if ignored is None else ignored)


def test_timestamp_only_change_is_ignored(tmp_path):
    result = changes(tmp_path, [('docProps/core.xml', core())],
                     [('docProps/core.xml', core(created='2027-05-05', modified='2027-05-06'))])
    assert result == {'added': [], 'removed': [], 'changed': [], 'ignored': ['docProps/core.xml']}


def test_non_timestamp_core_change_is_still_detected(tmp_path):
    result = changes(tmp_path, [('docProps/core.xml', core())],
                     [('docProps/core.xml', core(title='Other', created='2027-05-05'))])
    assert result['changed'] == ['docProps/core.xml'] and not result['ignored']


def test_configured_extra_field_and_nested_depth_are_ignored(tmp_path):
    table = {'docProps/app.xml': {'revision': '{urn:x}revision'}}
    left = [('docProps/app.xml', '<a xmlns:x="urn:x"><wrap><x:revision>1</x:revision></wrap><keep>k</keep></a>')]
    right = [('docProps/app.xml', '<a xmlns:x="urn:x"><wrap><x:revision>9</x:revision></wrap><keep>k</keep></a>')]
    assert changes(tmp_path, left, right, table)['ignored'] == ['docProps/app.xml']
    assert changes(tmp_path, left, right)['changed'] == ['docProps/app.xml']  # not in the default table
    changed = [('docProps/app.xml', '<a xmlns:x="urn:x"><wrap><x:revision>9</x:revision></wrap><keep>z</keep></a>')]
    assert changes(tmp_path, left, changed, table)['changed'] == ['docProps/app.xml']


def test_unparseable_xml_falls_back_to_bytes(tmp_path):
    same = changes(tmp_path, [('docProps/core.xml', '<broken')], [('docProps/core.xml', '<broken')])
    assert same == {'added': [], 'removed': [], 'changed': [], 'ignored': []}
    different = changes(tmp_path, [('docProps/core.xml', '<broken')], [('docProps/core.xml', '<broken again')])
    assert different['changed'] == ['docProps/core.xml']


@pytest.mark.filterwarnings('ignore:Duplicate name')
def test_member_additions_removals_and_duplicates(tmp_path):
    result = changes(tmp_path, [('a.txt', 'x'), ('gone.txt', 'y'), ('dup.txt', '1'), ('dup.txt', '2')],
                     [('a.txt', 'x'), ('new.txt', 'z'), ('dup.txt', '1'), ('dup.txt', '1')])
    assert result['added'] == ['new.txt'] and result['removed'] == ['gone.txt']
    assert result['changed'] == ['dup.txt']


def test_any_zip_package_is_compared_not_only_office_suffixes(project):
    adapter, a = capture(project)
    _, b = capture(project, 'second')
    for run, title in ((a, 'T'), (b, 'Changed')):
        package(run / 'example/default/exports/data.xlsx', [('docProps/core.xml', core(title=title))])
    refresh(a); refresh(b)
    result = adapter.compare(a, b)
    assert not result['equal']
    assert any(e['path'].endswith('data.xlsx') and e['status'] == 'changed' for e in result['entries'])


def test_docx_timestamp_difference_is_reported_as_ignored_not_changed(project):
    adapter, a = capture(project)
    _, b = capture(project, 'second')
    for run, stamp in ((a, '2026-01-01'), (b, '2027-02-02')):
        docx = run / 'example/default/exports/example.docx'
        package(docx, [('word/document.xml', '<document>count</document>'),
                       ('docProps/core.xml', core(created=stamp, modified=stamp))])
    refresh(a); refresh(b)
    result = adapter.compare(a, b)
    assert result['equal'] and not result['entries']
    ignored = result['ignored_package_metadata']
    assert [(i['run'], i['path'], i['members']) for i in ignored] == [
        ('example/default', 'exports/example.docx', ['docProps/core.xml'])]
    text = (b / 'review.html')
    adapter.html_report(a, b, text, result=result)
    assert 'docProps/core.xml' in text.read_text()


# --- Comparison result structure -----------------------------------------------------

def test_structured_entries_and_run_changes(project):
    adapter, a = capture(project)
    _, b = capture(project, 'second')
    (b / 'example/default/exports/example.md').write_text('different')
    (b / 'example/default/exports/extra.md').write_text('extra')
    (a / 'example/default/exports/only-baseline.md').write_text('old')
    refresh(a); refresh(b)
    result = adapter.compare(a, b)
    statuses = {(e['path'], e['status']) for e in result['entries']}
    assert {('exports/example.md', 'changed'), ('exports/extra.md', 'added'),
            ('exports/only-baseline.md', 'removed')} <= statuses
    assert all({'run', 'path', 'status', 'reason'} <= set(e) for e in result['entries'])
    assert result['difference_count'] == len(result['differences']) == len(result['entries'])
    assert not any(result['run_changes'].values())


def test_run_added_and_removed_are_reported(project):
    full_adapter, full = capture(project, 'full')
    _, one = capture(project, 'one', report='earlier')
    result = full_adapter.compare(one, full)
    assert not result['equal']
    assert result['run_changes']['added'] and not result['run_changes']['removed']
    assert 'manifest.json: the runs differ' in result['differences']
    assert one.exists()
    reverse = full_adapter.compare(full, one)
    assert reverse['run_changes']['removed']


# --- Acceptance, self-test, CLI additions --------------------------------------------

def test_accept_refuses_captures_outside_snapshot_storage(project, tmp_path_factory):
    adapter, a = capture(project)
    outside = tmp_path_factory.mktemp('outside') / 'copy'
    shutil.copytree(a, outside)
    with pytest.raises(ValueError, match='outside'):
        adapter.accept(outside)
    assert not (project / '.snapshots/accepted').exists()
    assert main(['--project-root', str(project), 'accept', str(outside)]) == 2
    assert not (project / '.snapshots/accepted').exists()
    adapter.accept(a)
    assert (project / '.snapshots/accepted').resolve() == a.resolve()


def test_self_test_detects_mutation_of_a_real_capture(project):
    adapter, a = capture(project)
    mutated = project / 'mutated'
    shutil.copytree(a, mutated)
    report = mutated / adapter.self_test_report
    report.write_bytes(report.read_bytes() + b'\nIntentional mutation.\n')
    refresh(mutated)
    result = adapter.compare(a, mutated)
    assert not result['equal']
    assert f'{adapter.self_test_report.as_posix()}: differs' in result['differences']
    assert adapter.compare(a, a)['equal']


def test_compare_output_and_repeat_baseline(project, capsys):
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', 'first-run']) == 0
    assert main(prefix + ['capture', 'second-run']) == 0
    target = project / 'reviews-out' / 'mine.html'
    target.parent.mkdir()
    assert main(prefix + ['compare', 'first-run', 'second-run', '--output', str(target)]) == 0
    assert target.is_file() and 'Notebook baseline review' in target.read_text()
    # repeat compares against an explicit baseline instead of accepted (none exists yet here).
    assert main(prefix + ['repeat', 'third-run', '--baseline', 'first-run']) == 0
    comparison = json.loads((project / 'third-run/comparison.json').read_text())
    assert comparison['equal']
    capsys.readouterr()


def test_repeat_of_one_report_is_compared_with_that_report_only(project, capsys):
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', 'all-reports']) == 0
    assert main(prefix + ['repeat', 'one', '--report', 'earlier', '--baseline', 'all-reports']) == 0
    comparison = json.loads((project / 'one/comparison.json').read_text())
    assert comparison['equal'] and comparison['run_changes'] == {'added': [], 'removed': []}
    assert main(prefix + ['compare', 'all-reports', 'one', '--report', 'earlier']) == 0
    assert main(prefix + ['compare', 'all-reports', 'one']) == 1  # without --report the other report is missing
    capsys.readouterr()


def test_kernel_precedence(project, monkeypatch):
    seen = []
    monkeypatch.setattr(SnapshotAdapter, 'capture', lambda self, destination, kernel: (seen.append(kernel), destination.mkdir(parents=True)))
    prefix = ['--project-root', str(project)]
    monkeypatch.delenv('SNAPSHOT_KERNEL', raising=False)
    main(prefix + ['capture', 'k1'])
    monkeypatch.setenv('SNAPSHOT_KERNEL', 'from-env')
    main(prefix + ['capture', 'k2'])
    main(prefix + ['--kernel-name', 'from-flag', 'capture', 'k3'])
    assert seen == ['snapshot-project', 'from-env', 'from-flag']


def test_acceptance_is_logged(project):
    adapter, a = capture(project)
    _, b = capture(project, 'second')
    adapter.accept(a)
    adapter.accept(b)
    log = project / '.snapshots/acceptance.jsonl'
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert [r['capture'] for r in records] == ['first', 'second']
    assert records[1]['manifest_sha256'] == adapter.sha256(b / 'manifest.json')
    assert {'accepted_at', 'path'} <= set(records[0])
    assert adapter.cleanup(dry_run=True)['removed'] == []  # the log is not a capture
    with pytest.raises(ValueError):
        adapter.accept(project)  # a rejected acceptance is not logged
    assert len(log.read_text().splitlines()) == 2


def test_review_offers_diff_view_toggle_defaulting_to_line_by_line(project):
    adapter, a = capture(project)
    _, b = capture(project, 'second')
    (b / 'example/default/exports/example.md').write_text('changed')
    refresh(b)
    adapter.html_report(a, b, b / 'review.html')
    text = (b / 'review.html').read_text()
    assert 'name="format" value="line-by-line" checked' in text
    assert 'value="side-by-side"' in text and "renderDiffs('line-by-line')" in text


def test_close_enough_card_names_ignored_fields_and_is_counted_separately(project):
    adapter, a = capture(project)
    _, b = capture(project, 'second')
    for run, stamp in ((a, '2026-01-01'), (b, '2027-02-02')):
        package(run / 'example/default/exports/example.docx', [
            ('word/document.xml', '<document>count</document>'), ('docProps/core.xml', core(created=stamp, modified=stamp))])
    refresh(a); refresh(b)
    result = adapter.html_report(a, b, b / 'review.html')
    text = (b / 'review.html').read_text()
    assert result['changed'] == 0 and result['run_file_changes'] == 0
    assert 'CLOSE ENOUGH' in text and '1 CLOSE ENOUGH metadata difference(s)' in text
    assert '<code>created</code>' in text and '<code>modified</code>' in text
    assert 'docProps/core.xml' in text and 'not counted as a change' in text
    # A real change in the same package is a change card, with the ignored part still separate.
    package(b / 'example/default/exports/example.docx', [
        ('word/document.xml', '<document>other</document>'), ('docProps/core.xml', core(created='2027-02-02', modified='2027-02-02'))])
    refresh(b)
    result = adapter.html_report(a, b, b / 'review.html')
    assert result['changed'] == 1
    assert '1 CLOSE ENOUGH metadata difference(s)' in (b / 'review.html').read_text()


@pytest.mark.parametrize('policy,sorted_preview', [('ordered', False), ('unordered', True)])
def test_tsv_preview_sorts_rows_only_when_comparison_ignores_order(project, policy, sorted_preview):
    registry = project / 'config/reports.toml'
    registry.write_text(registry.read_text() + f'\n[snapshot]\npng = "pixels"\ntsv = "{policy}"\n')
    adapter, a = capture(project)
    _, b = capture(project, 'second')
    (a / 'example/default/exports/tables/counts.tsv').write_text('Count\n9\n1\n')
    (b / 'example/default/exports/tables/counts.tsv').write_text('Count\n1\n9\n2\n')
    refresh(a); refresh(b)
    preview = adapter._review_diff(a / 'example/default/exports/tables/counts.tsv',
                                   b / 'example/default/exports/tables/counts.tsv', 'counts.tsv')
    lines = preview.splitlines()
    if sorted_preview:
        assert '+2' in lines and not any(l in {'-9', '+9', '-1', '+1'} for l in lines)
    else:
        assert '-9' in lines or '+1' in lines  # order-only moves are visible


def test_base_tsv_columns_can_be_excluded_by_adapter_hook(tmp_path):
    class Runner(SnapshotAdapter):
        def __init__(self):
            pass
        def ignored_tsv_columns(self, path):
            return {'sha256'}
    left, right = tmp_path / 'a.tsv', tmp_path / 'b.tsv'
    left.write_text('name\tsha256\nx\t1\n')
    right.write_text('name\tsha256\nx\t2\n')
    runner = Runner()
    assert BaselineRunner._artifact_value(runner, left) == BaselineRunner._artifact_value(runner, right)
    right.write_text('name\tsha256\ny\t2\n')
    assert BaselineRunner._artifact_value(runner, left) != BaselineRunner._artifact_value(runner, right)
    assert BaselineRunner.ignored_tsv_columns(object(), left) == set()  # default: nothing excluded


def test_help_documents_exit_codes_lock_and_command_details(capsys):
    from notebook_project.snapshot_cli import main
    assert main(['help']) == 0
    out = capsys.readouterr().out
    assert 'Exit codes' in out and '.operation-lock' in out and '$SNAPSHOT_KERNEL' in out
    assert main(['help', 'accept']) == 0
    assert 'acceptance.jsonl' in capsys.readouterr().out
    assert main(['help', 'compare']) == 0
    assert 'CLOSE ENOUGH' in capsys.readouterr().out


def _snapshots(project):
    return sorted(p.name for p in (project / '.snapshots').iterdir()
                  if p.is_dir() and not p.is_symlink() and (p / 'manifest.json').is_file())


def test_automatic_cleanup_is_off_by_default(project, capsys):
    prefix = ['--project-root', str(project)]
    for name in ('one', 'two', 'three'):
        assert main(prefix + ['capture', f'.snapshots/{name}']) == 0
    assert _snapshots(project) == ['one', 'three', 'two']
    assert '"cleanup"' not in capsys.readouterr().out


def test_configured_cleanup_prunes_after_capture_and_reports_it(project, capsys):
    (project / 'config/reports.toml').write_text(CONFIG + '\n[snapshot.cleanup]\nenabled = true\nkeep_newest = 1\n')
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/one']) == 0
    capsys.readouterr()
    assert main(prefix + ['capture', '.snapshots/two']) == 0
    result = json.loads(capsys.readouterr().out)
    assert _snapshots(project) == ['two']
    assert [p.rsplit('/', 1)[1] for p in result['cleanup']['removed']] == ['one']
    assert list(result['cleanup']['kept_because'].values()) == ['named on the command line; target of the latest link; one of the newest 1']
    # Retention is housekeeping and must not become part of the recorded comparison policy.
    assert 'cleanup' not in json.loads((project / '.snapshots/two/manifest.json').read_text())['comparison_policy']


def test_cleanup_keeps_what_the_command_line_names(project, capsys):
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/old-baseline']) == 0
    assert main(prefix + ['capture', '.snapshots/middle']) == 0
    capsys.readouterr()
    # old-baseline is neither accepted, latest, nor within keep=0, but was named by --baseline.
    assert main(prefix + ['repeat', '--baseline', '.snapshots/old-baseline', '--cleanup', '--keep-newest', '0', '.snapshots/new']) in {0, 1}
    result = json.loads(capsys.readouterr().out)
    assert _snapshots(project) == ['new', 'old-baseline']
    assert result['cleanup']['kept_because'][str((project / '.snapshots/old-baseline').resolve())] == 'named on the command line'
    assert [p.rsplit('/', 1)[1] for p in result['cleanup']['removed']] == ['middle']


def test_failed_capture_deletes_nothing(project):
    (project / 'config/reports.toml').write_text(CONFIG + '\n[snapshot.cleanup]\nenabled = true\nkeep_newest = 0\n')
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/one']) == 0
    assert main(prefix + ['capture', '.snapshots/one']) == 2  # destination exists: capture fails
    assert _snapshots(project) == ['one']


def test_cleanup_after_capture_removes_a_corrupt_older_capture(project, capsys):
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/one']) == 0
    (project / '.snapshots/one/example/default/exports/example.md').write_text('corrupt')
    capsys.readouterr()
    assert main(prefix + ['capture', '.snapshots/two', '--cleanup', '--keep-newest', '0']) == 0
    assert 'error' not in json.loads(capsys.readouterr().out)['cleanup']
    assert _snapshots(project) == ['two']


def test_retention_setting_is_validated(project):
    (project / 'config/reports.toml').write_text(CONFIG + '\n[snapshot.cleanup]\nkeep_newest = -1\n')
    with pytest.raises(ValueError, match='keep_newest'):
        SnapshotAdapter(project)


def test_cleanup_flags_override_the_config_for_one_run(project, capsys):
    (project / 'config/reports.toml').write_text(CONFIG + '\n[snapshot.cleanup]\nenabled = true\nkeep_newest = 0\n')
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/one']) == 0
    assert main(prefix + ['capture', '.snapshots/two', '--no-cleanup']) == 0
    assert _snapshots(project) == ['one', 'two']
    assert main(prefix + ['capture', '.snapshots/three', '--keep-newest', '2']) == 0
    assert _snapshots(project) == ['three', 'two']
    capsys.readouterr()


def test_keep_newest_without_cleanup_is_an_error(project, capsys):
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/one', '--keep-newest', '2']) == 2
    assert 'needs cleanup turned on' in capsys.readouterr().err
    assert _snapshots(project) == []


def test_manual_cleanup_uses_the_configured_keep_newest(project, capsys):
    (project / 'config/reports.toml').write_text(CONFIG + '\n[snapshot.cleanup]\nkeep_newest = 1\n')
    prefix = ['--project-root', str(project)]
    for name in ('one', 'two'):
        assert main(prefix + ['capture', f'.snapshots/{name}']) == 0
    capsys.readouterr()
    assert main(prefix + ['cleanup', '--apply']) == 0
    assert _snapshots(project) == ['two']


def test_verify_reports_whether_inputs_are_unchanged_without_failing(project):
    adapter,run=capture(project)
    assert adapter.verify(run)['inputs_current']=={'matches':True,'changed':[],'missing':[]}
    (project/'inputs/data.csv').write_text('id\n002\n')
    result=adapter.verify(run)  # still valid evidence
    assert result['inputs_current']=={'matches':False,'changed':['inputs/data.csv'],'missing':[]}
    (project/'inputs/data.csv').unlink()
    assert adapter.verify(run)['inputs_current']['missing']==['inputs/data.csv']


def test_capture_runs_in_the_real_project_and_copies_no_code(project):
    adapter,run=capture(project)
    runs=[json.loads(line) for line in (project/'executions.jsonl').read_text().splitlines()]
    assert runs and all(r['cwd']==str(project) and r['parameters']['PROJECT_ROOT']==str(project) for r in runs)
    # The materialized notebook is scratch, not written into the project.
    assert not list(project.glob('*.ipynb')) and not (project/'notebooks/example.ipynb').exists()
    assert not (run/'preserved').exists() and not any(p.name=='example.py' for p in run.rglob('*'))
    assert adapter.verify(run)['verified']


def test_kernel_spec_is_kept_in_the_capture_and_used_for_the_run(project):
    adapter,run=capture(project)
    spec=json.loads((run/'jupyter/kernels/snapshot-project/kernel.json').read_text())
    assert spec['argv'][1:3]==['-m','notebook_project.kernel'] and spec['env']['MPLBACKEND']=='Agg'
    assert set(spec['env'])=={'MPLBACKEND','PYTHONDONTWRITEBYTECODE'}  # no temp-directory paths
    runs=[json.loads(line) for line in (project/'executions.jsonl').read_text().splitlines()]
    assert all(r['jupyter_path'].endswith('/jupyter') for r in runs)
    assert adapter.verify(run)['verified']  # the kernel directory is accepted as capture content


def test_config_and_lockfile_are_saved_from_the_project(project):
    _,run=capture(project)
    assert (run/'project/config/reports.toml').read_text()==(project/'config/reports.toml').read_text()
    assert (run/'project/poetry.lock').read_text()=='fixture lock'


def test_verify_warns_loudly_when_inputs_differ(project, capsys):
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/one']) == 0
    capsys.readouterr()
    assert main(prefix + ['verify', '.snapshots/one']) == 0
    assert 'INPUT FILES DIFFER' not in capsys.readouterr().err
    (project / 'inputs/data.csv').write_text('id\n002\n')
    assert main(prefix + ['verify', '.snapshots/one']) == 0  # still valid evidence
    err = capsys.readouterr().err
    assert 'INPUT FILES DIFFER' in err and 'inputs/data.csv (changed)' in err


def test_repeat_warns_when_baseline_inputs_differ(project, capsys):
    prefix = ['--project-root', str(project)]
    assert main(prefix + ['capture', '.snapshots/old']) == 0
    (project / 'inputs/data.csv').write_text('id\n002\n')
    capsys.readouterr()
    main(prefix + ['repeat', '--baseline', '.snapshots/old', '.snapshots/new'])
    err = capsys.readouterr().err
    assert 'INPUT FILES DIFFER' in err and 'DIFFERENT input files' in err and 'inputs/data.csv (changed)' in err


def test_html_review_shows_an_input_warning_only_when_inputs_differ(project):
    adapter, a = capture(project)
    _, same = capture(project, 'same')
    adapter.html_report(a, same, project / 'plain.html')
    assert 'INPUT FILES DIFFER' not in (project / 'plain.html').read_text()
    (project / 'inputs/data.csv').write_text('id\n002\n')
    _, other = capture(project, 'other')
    adapter.html_report(a, other, project / 'review.html')
    text = (project / 'review.html').read_text()
    assert 'INPUT FILES DIFFER' in text and 'inputs/data.csv (changed)' in text
    assert text.index('INPUT FILES DIFFER') < text.index('class="counts"')


def test_verify_rejects_manifest_names_that_escape_the_capture(project):
    adapter,run=capture(project)
    data=json.loads((run/'manifest.json').read_text())
    data['runs']['../outside']=data['runs'].pop('example/default')
    (run/'manifest.json').write_text(json.dumps(data))
    with pytest.raises(ValueError,match='safe relative path'):
        adapter.verify(run)


def test_captures_in_earlier_layouts_still_verify(project):
    adapter,run=capture(project)
    data=json.loads((run/'manifest.json').read_text())
    # copied-runner-2 kept config and lockfile in saved/ (and had no jupyter/ directory).
    (run/'project').rename(run/'saved'); shutil.rmtree(run/'jupyter')
    data['snapshot_format']='copied-runner-2'
    (run/'manifest.json').write_text(json.dumps(data))
    assert adapter.verify(run)['verified']


@pytest.mark.parametrize('name',['project','jupyter'])  # the file names cannot be report ids anyway
def test_report_ids_cannot_clash_with_the_capture_layout(project,name):
    (project/'config/reports.toml').write_text(CONFIG.replace('[reports.example]',f'[reports.{name}]',1))
    with pytest.raises(ValueError,match='reserved'):
        SnapshotAdapter(project)


@pytest.mark.parametrize('command',['capture','repeat'])
def test_apply_and_dry_run_belong_only_to_cleanup(project,command):
    for flag in ('--apply','--dry-run'):
        with pytest.raises(SystemExit) as exc:
            main(['--project-root',str(project),command,flag])
        assert exc.value.code==2


def _git(project, *args):
    subprocess.run(['git','-c','user.name=t','-c','user.email=t@example.com',*args],cwd=project,check=True,capture_output=True)


def _repo(project):
    (project/'.gitignore').write_text('.snapshots/\n*.ipynb\nexecutions.jsonl\n')
    _git(project,'init','-q'); _git(project,'add','-A'); _git(project,'commit','-q','-m','start')


def _manifest(run):
    return json.loads((run/'manifest.json').read_text())


def test_git_provenance_records_commit_cleanliness_and_names_only(project,capsys):
    _repo(project)
    capsys.readouterr()
    _,clean=capture(project,'clean')
    assert 'WARNING' not in capsys.readouterr().err
    git=_manifest(clean)['git']
    assert git['clean'] is True and git['changed_files']==[] and len(git['commit'])==40
    # No scan of the working tree: scratch files only appear as names, never as hashes.
    (project/'plans').mkdir(); (project/'plans/notes.md').write_text('private notes')
    (project/'notebooks/example.py').write_text('# %% tags=["parameters"]\nVALUE = None\n# edited\n')
    _,dirty=capture(project,'dirty')
    err=capsys.readouterr().err
    assert 'unclean working tree' in err and 'plans/notes.md' in err and 'notebooks/example.py' in err
    git=_manifest(dirty)['git']
    assert git['clean'] is False and git['changed_files']==['notebooks/example.py','plans/notes.md']
    assert set(git)=={'commit','clean','changed_files'}


def test_capture_without_git_says_so_and_still_works(project,capsys):
    _,run=capture(project)
    assert 'no Git revision recorded (not a Git repository)' in capsys.readouterr().err
    git=_manifest(run)['git']
    assert git['commit'] is None and git['note']=='not a Git repository'


def test_a_repository_with_no_commits_is_recorded_as_unavailable(project):
    _git(project,'init','-q')
    _,run=capture(project)
    assert _manifest(run)['git']['note']=='the repository has no commits yet'


def test_git_not_installed_is_recorded_as_unavailable(project,monkeypatch):
    (project/'.git').mkdir()  # looks like a repository; running git will not work
    real=subprocess.run
    def run(command,*args,**kwargs):
        if command[0]=='git':
            raise FileNotFoundError('git')
        return real(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    _,run_dir=capture(project)
    assert _manifest(run_dir)['git']['note']=='git is not installed'


def test_a_failing_git_stops_the_capture_with_its_message_unless_skipped(project,capsys):
    (project/'.git').mkdir()  # a directory that is not a valid repository: git itself fails
    with pytest.raises(RuntimeError,match=r'(?s)git rev-parse.*failed.*--no-git'):
        capture(project)
    assert not (project/'.snapshots/first').exists()
    prefix=['--project-root',str(project)]
    assert main(prefix+['capture','--no-git','.snapshots/skipped'])==0
    assert 'WARNING: no Git revision recorded (skipped (--no-git))' in capsys.readouterr().err
    git=json.loads((project/'.snapshots/skipped/manifest.json').read_text())['git']
    assert git['note']=='skipped (--no-git)' and git['commit'] is None
    assert json.loads((project/'.snapshots/skipped/manifest.json').read_text())['inputs']  # still recorded


def test_provenance_describes_the_start_of_the_run_and_is_not_rechecked(project,capsys,monkeypatch):
    start_hash=SnapshotAdapter.sha256(None,project/'inputs/data.csv')
    start_config=SnapshotAdapter.sha256(None,project/'config/reports.toml')
    export=SnapshotAdapter.export_report
    def export_and_change(self,executed,mirror):
        export(self,executed,mirror)
        (project/'inputs/data.csv').write_text('id\n9999\n')  # edited while the run is in progress
        (project/'config/reports.toml').write_text((project/'config/reports.toml').read_text()+'\n# edited\n')
    monkeypatch.setattr(SnapshotAdapter,'export_report',export_and_change)
    capsys.readouterr()
    adapter,run=capture(project)  # not aborted, and nothing claims the files stayed the same
    data=_manifest(run)
    assert data['inputs']=={'inputs/data.csv':start_hash} and 'changed_during_run' not in data
    # The saved copy and its recorded hash are the config the capture started with.
    assert data['saved_files']['config/reports.toml']==start_config
    assert SnapshotAdapter.sha256(None,run/'project/config/reports.toml')==start_config
    assert 'WARNING: files changed' not in capsys.readouterr().err
    assert adapter.verify(run)['inputs_current']['changed']==['inputs/data.csv']


def _relocate(project):
    """The owner's layout: <top>/code (the repository), <top>/data, <top>/snapshots."""
    top=project
    code=top/'code'; code.mkdir()
    for name in ('config','notebooks','poetry.lock'):
        shutil.move(str(top/name),str(code/name))
    shutil.move(str(top/'inputs'),str(top/'data'))
    (code/'config/reports.toml').write_text(
        CONFIG.replace('input_root = "inputs"','input_root = "../data"')+'\n[snapshot]\ndirectory = "../snapshots"\n')
    return top,code


def test_inputs_and_snapshots_can_live_outside_the_repository(project):
    top,code=_relocate(project)
    adapter=SnapshotAdapter(code)
    assert adapter.baseline_root==top/'snapshots'
    adapter.capture(top/'snapshots'/'first',adapter.default_kernel_name)
    run=top/'snapshots/first'
    # Input names are relative to the common parent, so they read data/... and hold no machine paths.
    assert _manifest(run)['inputs']=={'data/data.csv':SnapshotAdapter.sha256(None,top/'data/data.csv')}
    assert adapter.verify(run)['inputs_current']=={'matches':True,'changed':[],'missing':[]}
    assert not (code/'.snapshots').exists()
    runs=[json.loads(line) for line in (top/'executions.jsonl').read_text().splitlines()]
    assert all(r['parameters']['INPUT_ROOT']==str(top/'data') and r['cwd']==str(code) for r in runs)
    assert all(r['parameters']['AUTOMATED_RUN'] is True for r in runs)


def test_snapshot_commands_use_the_configured_directory(project,capsys):
    top,code=_relocate(project)
    prefix=['--project-root',str(code)]
    assert main(prefix+['capture'])==0
    (capture_dir,)=[p for p in (top/'snapshots').iterdir() if p.is_dir() and not p.is_symlink()]
    assert (top/'snapshots/latest').resolve()==capture_dir.resolve()
    assert main(prefix+['accept'])==0 and (top/'snapshots/accepted').is_symlink()
    capsys.readouterr()
    assert main(prefix+['verify'])==0 and main(prefix+['cleanup'])==0
    assert not (code/'.snapshots').exists()


def test_a_self_contained_project_keeps_the_default_snapshot_directory(project):
    adapter=SnapshotAdapter(project)
    assert adapter.baseline_root==project/'.snapshots' and adapter.base_dir==project


@pytest.mark.parametrize('value',['/abs/snapshots','',  'a\\b'])
def test_snapshot_directory_must_be_a_relative_path(project,value):
    (project/'config/reports.toml').write_text(CONFIG+f'\n[snapshot]\ndirectory = "{value}"\n'.replace('\\','\\\\'))
    with pytest.raises(ValueError,match='directory'):
        SnapshotAdapter(project)


def test_input_patterns_are_expanded_and_hashed_individually(project,monkeypatch):
    (project/'inputs/sub/deeper').mkdir(parents=True)
    (project/'inputs/sub/a.csv').write_text('a\n1\n'); (project/'inputs/sub/deeper/b.csv').write_text('b\n2\n')
    (project/'inputs/sub/ignored.txt').write_text('not matched')
    monkeypatch.setattr(sys.modules[__name__],'READS',['data.csv','sub/**/*.csv'])
    _,run=capture(project)
    assert sorted(_manifest(run)['inputs'])==['inputs/data.csv','inputs/sub/a.csv','inputs/sub/deeper/b.csv']


def test_an_input_pattern_that_matches_nothing_is_an_error(project,monkeypatch):
    monkeypatch.setattr(sys.modules[__name__],'READS',['data.csv','missing/*.csv'])
    with pytest.raises(FileNotFoundError,match=r'Required input is missing: missing/\*\.csv'):
        capture(project)


def test_cell_timeout_and_quiet_progress_are_applied_to_every_notebook_run(project):
    capture(project,'default')
    (project/'config/reports.toml').write_text(CONFIG+'\n'+VARIANT+'\n[snapshot]\ntimeout = 300\n')
    capture(project,'configured')
    runs=[json.loads(line) for line in (project/'executions.jsonl').read_text().splitlines()]
    assert [r['timeout'] for r in runs]==[120,120,300,300] and not any(r['progress'] for r in runs)  # stderr is not a terminal here


def test_progress_bar_is_shown_only_when_stderr_is_a_terminal(project,monkeypatch):
    class Terminal(io.StringIO):
        def isatty(self):
            return True
    monkeypatch.setattr(sys,'stderr',Terminal())
    capture(project)
    runs=[json.loads(line) for line in (project/'executions.jsonl').read_text().splitlines()]
    assert runs and all(r['progress'] is True for r in runs)


@pytest.mark.parametrize('value',['0','-5','"fast"','true'])
def test_timeout_must_be_a_positive_number_of_seconds(project,value):
    (project/'config/reports.toml').write_text(CONFIG+f'\n[snapshot]\ntimeout = {value}\n')
    with pytest.raises(ValueError,match='timeout'):
        SnapshotAdapter(project)


def _with_manifest_table(monkeypatch):
    """Exports gain a table whose sha256 column changes on every capture (like a source manifest)."""
    export=SnapshotAdapter.export_report
    counter=iter(range(100))
    def export_with_manifest(self,executed,mirror):
        export(self,executed,mirror)
        (self.exports_directory(mirror)/'tables/source_manifest.tsv').write_text(f'file\tsha256\ndata.csv\t{next(counter)}\n')
    monkeypatch.setattr(SnapshotAdapter,'export_report',export_with_manifest)


def test_ignored_tsv_columns_are_left_out_of_the_comparison(project,monkeypatch):
    _with_manifest_table(monkeypatch)
    adapter,a=capture(project,'a'); _,b=capture(project,'b')
    assert not adapter.compare(a,b)['equal']  # the hash column differs
    (project/'config/reports.toml').write_text(CONFIG+'\n[snapshot.ignore_tsv_columns]\n"source_manifest.tsv" = ["sha256"]\n')
    adapter,c=capture(project,'c'); _,d=capture(project,'d')
    result=adapter.compare(c,d)
    assert result['equal'], result['differences']
    assert _manifest(c)['comparison_policy']['ignore_tsv_columns']=={'source_manifest.tsv':['sha256']}
    # Changing what is ignored is a change of policy, not a silent one.
    assert 'Comparison policy differs' in adapter.compare(a,c)['differences']


@pytest.mark.parametrize('value',['"sha256"','{ "x.tsv" = [] }','{ "x.tsv" = "sha256" }','{ "x.tsv" = [1] }'])
def test_ignore_tsv_columns_must_map_file_names_to_column_lists(project,value):
    (project/'config/reports.toml').write_text(CONFIG+f'\n[snapshot]\nignore_tsv_columns = {value}\n')
    with pytest.raises(ValueError,match='ignore_tsv_columns'):
        SnapshotAdapter(project)


# --- sealing: every run ends with a manifest of what is in its exports --------------

def test_a_capture_seals_each_reports_exports(project):
    adapter,run=capture(project)
    for label,report_id,value in (('example/default','example',40),('earlier/default','earlier',41)):
        exports=run/label/'exports'
        manifest=json.loads((exports/'manifest.json').read_text())
        assert manifest['status']=='complete' and manifest['kind']=='run' and manifest['report_id']==report_id
        assert manifest['parameters']=={'VALUE':value}  # the report's own settings
        assert set(manifest['artifacts'])=={p.relative_to(exports).as_posix() for p in exports.rglob('*') if p.is_file() and p.name!='manifest.json'}
        assert manifest['inputs']=={'data.csv':SnapshotAdapter.sha256(None,project/'inputs/data.csv')}
        assert manifest['lock_sha256'] and manifest['python'] and manifest['platform']
    assert adapter.verify(run)['verified']


def test_inputs_under_an_unredacted_directory_are_recorded(project):
    _,run=capture(project)
    assert json.loads((run/'example/default/exports/manifest.json').read_text())['unredacted_inputs']==[]
    (project/'inputs/.unredacted').write_text('do not publish')
    _,run=capture(project,'second')
    for label in ('example/default','earlier/default'):
        assert json.loads((run/label/'exports/manifest.json').read_text())['unredacted_inputs']==['data.csv']


def test_manifests_are_compared_by_what_was_asked_of_the_run_not_what_it_ran_on(project, tmp_path):
    adapter=SnapshotAdapter(project)
    manifest={'schema_version':3,'kind':'run','status':'complete','report_id':'example','report_config':'config/reports.toml',
              'parameters':{'VALUE':40},'run_id':'a','created_at':'then','git':{'commit':'1'},'artifacts':{'x':'1'},
              'inputs':{'data.csv':'h'},'lock_sha256':'l','python':'3.14.0','pandoc':'pandoc 3.1'}
    first,second=tmp_path/'first'/'manifest.json',tmp_path/'second'/'manifest.json'
    for path,change in ((first,{}),(second,{'run_id':'b','created_at':'now','git':{'commit':'2'},'artifacts':{'x':'2'},
                                            'inputs':{'data.csv':'other'},'lock_sha256':'m','python':'3.15.0','pandoc':'pandoc 4'})):
        path.parent.mkdir()
        path.write_text(json.dumps({**manifest,**change}))
    assert adapter._artifact_value(first)==adapter._artifact_value(second)
    second.write_text(json.dumps({**manifest,'parameters':{'VALUE':41}}))
    assert adapter._artifact_value(first)!=adapter._artifact_value(second)


def test_a_capture_refuses_when_the_environment_has_drifted_from_the_lock(project, monkeypatch):
    def drifted(root):
        raise RuntimeError('The installed environment does not match poetry.lock (run `poetry sync`)')

    monkeypatch.setattr('notebook_project.seal.require_locked_environment',drifted)
    with pytest.raises(RuntimeError,match='poetry sync'):
        capture(project)


def test_a_manifest_that_would_record_an_absolute_path_is_refused(project, tmp_path, monkeypatch):
    from notebook_project import seal
    adapter=SnapshotAdapter(project)
    exports=tmp_path/'exports'
    exports.mkdir()
    InputFiles(project/'inputs',exports).file('data.csv')
    monkeypatch.setattr(seal,'produced_files',lambda directory:{'/etc/passwd':'0'})
    with pytest.raises(ValueError,match='absolute paths'):
        seal.seal_exports(adapter,'example/default',exports)
    assert json.loads((exports/'manifest.json').read_text())['status']=='unsealed'  # still only the notebook's partial manifest


def test_folders_are_compared_with_their_manifest_file_by_file(tmp_path):
    from notebook_project.seal import compare_folder, produced_files
    (tmp_path/'sub').mkdir()
    (tmp_path/'report.md').write_text('one')
    (tmp_path/'sub'/'t.tsv').write_text('t')
    (tmp_path/'.DS_Store').write_text('junk')
    (tmp_path/'failed-run').mkdir()
    (tmp_path/'failed-run'/'executed.ipynb').write_text('{}')
    (tmp_path/'manifest.json').write_text('{}')
    listed=produced_files(tmp_path)
    assert set(listed)=={'report.md','sub/t.tsv'}  # not the manifest, the junk or a failed run's notebook
    found=compare_folder(tmp_path,{'artifacts':listed})
    assert (found.missing,found.unlisted,found.changed)==([],[],[]) and found.problems()==[]
    (tmp_path/'report.md').write_text('edited')
    (tmp_path/'sub'/'t.tsv').unlink()
    (tmp_path/'extra.txt').write_text('x')
    found=compare_folder(tmp_path,{'artifacts':listed})
    assert found.problems()==['missing: sub/t.tsv','not listed in the manifest: extra.txt','changed since it was hashed: report.md']


def test_two_reports_may_share_one_notebook(project):
    second = CONFIG.replace('[reports.example]', '[reports.second]').replace('slug = "example"', 'slug = "second"')
    second = second.replace('"example.md", "example.docx"', '"second.md", "second.docx"')
    second += 'parameters = { VALUE = 50 }\n'
    (project/'config/reports.toml').write_text(CONFIG + "\n" + VARIANT + "\n" + second)
    adapter, run = capture(project)
    assert set(adapter.verify(run)['runs']) == {'example/default', 'earlier/default', 'second/default'}
    used = {r['parameters']['REPORT_ID']: r['parameters']['VALUE'] for r in
            (json.loads(line) for line in (project/'executions.jsonl').read_text().splitlines())
            if r['parameters']['REPORT_ID'] == 'second' or 'VALUE' in r['parameters']}
    assert used['second'] == 50 and used['example'] in {40, 41}
    for name in ('example/default', 'second/default'):
        assert (run/name/'exports/manifest.json').is_file()


def test_a_report_naming_a_parameter_the_notebook_lacks_fails_when_the_registry_is_read(project):
    (project/'config/reports.toml').write_text(CONFIG + '\n' + VARIANT.replace('VALUE = 41', 'VALU = 41'))
    with pytest.raises(ValueError, match="does not have: VALU"):
        SnapshotAdapter(project)


def test_a_notebook_that_recorded_no_inputs_is_refused(project,monkeypatch):
    monkeypatch.setattr(sys.modules[__name__],'READS',[])
    with pytest.raises(RuntimeError,match='recorded no input files'):
        capture(project)


def test_the_seal_takes_only_the_inputs_from_the_notebooks_partial_manifest(project,tmp_path):
    from notebook_project import seal
    adapter=SnapshotAdapter(project)
    exports=tmp_path/'exports'
    exports.mkdir()
    InputFiles(project/'inputs',exports).file('data.csv')
    partial=json.loads((exports/'manifest.json').read_text())
    partial.update(git={'commit':'invented'},parameters={'VALUE':999},artifacts={'x':'0'},lock_sha256='invented')
    (exports/'manifest.json').write_text(json.dumps(partial))
    sealed=seal.seal_exports(adapter,'example/default',exports)
    assert sealed['status']=='complete' and sealed['inputs']==partial['inputs']
    assert sealed['git']!={'commit':'invented'} and sealed['parameters']=={'VALUE':40}
    assert sealed['artifacts']=={} and sealed['lock_sha256']!='invented'
    assert json.loads((exports/'manifest.json').read_text())==sealed


@pytest.mark.parametrize('bad',[{'../x':'0'*64},{'/etc/passwd':'0'*64},{'data.csv':'short'},['data.csv']])
def test_a_malformed_record_of_inputs_is_refused(project,tmp_path,bad):
    from notebook_project import seal
    exports=tmp_path/'exports'
    exports.mkdir()
    (exports/'manifest.json').write_text(json.dumps({'status':'unsealed','inputs':bad}))
    with pytest.raises((ValueError,RuntimeError)):
        seal.seal_exports(SnapshotAdapter(project),'example/default',exports)


@pytest.mark.parametrize('name',['t.csv','t.tsv'])
def test_the_review_shows_a_table_that_is_not_utf8(project,tmp_path,name):
    (tmp_path/name).write_bytes(b'id\n\xb0\n')
    preview=SnapshotAdapter(project)._review_diff(None,tmp_path/name,name)
    assert '+id' in preview and '\ufffd' in preview


def test_a_capture_made_before_the_code_required_another_export_is_still_verified(project, monkeypatch):
    adapter, run = capture(project)
    before = Report.report_files.fget
    monkeypatch.setattr(Report, 'report_files', property(lambda self: [*before(self), 'added-since.txt']))
    assert adapter.verify(run)['verified']  # held to what it recorded, so a new run can be compared with it
    with pytest.raises(RuntimeError, match='required exports missing: added-since.txt'):
        adapter.verify(run, complete=True)  # a capture being made or accepted is held to the code's list
