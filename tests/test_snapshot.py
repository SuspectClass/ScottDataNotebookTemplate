"""Copied-runner integration boundaries and snapshot CLI, without kernels."""
from pathlib import Path
import json
import shutil
import zipfile
import inspect

import nbformat
import pytest
from PIL import Image, PngImagePlugin

from notebook_project.snapshot_adapter import SnapshotAdapter
from notebook_project.snapshot_cli import main
from notebook_project.baseline_runner import BaselineRunner
from notebook_project.config import load_reports, effective_parameters

CONFIG = '''[[reports]]
id = "example"
source = "notebooks/example.py"
slug = "example"
title = "Example"
input_root = "inputs"
inputs = ["data.csv"]
parameters = { VALUE = 40 }
modes = { earlier = { VALUE = 41 } }
figures = { plot = "Synthetic count" }
required_templates = []
required_tables = ["counts"]
required_artifacts = ["example.md", "example.docx", "media/plot.png", "tables/counts.tsv"]
'''


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/reports.toml').write_text(CONFIG)
    (tmp_path / 'inputs').mkdir()
    (tmp_path / 'inputs/data.csv').write_text('id\n001\n')
    (tmp_path / 'notebooks').mkdir()
    (tmp_path / 'notebooks/example.py').write_text('# %% tags=["parameters"]\nVALUE = None\n')
    (tmp_path / 'poetry.lock').write_text('fixture lock')
    def execute(source, destination, *, parameters, **kwargs):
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
    monkeypatch.setattr(SnapshotAdapter, 'export_report', export)
    monkeypatch.setattr(SnapshotAdapter, 'git_identity', lambda self: {})
    return tmp_path


def capture(root, name='first', **selection):
    adapter=SnapshotAdapter(root, **selection)
    destination=root/'.snapshots'/name
    adapter.capture(destination,adapter.default_kernel_name)
    return adapter,destination


def refresh(path):
    data=json.loads((path/'manifest.json').read_text())
    for mode,record in data['runs'].items():
        record['artifact_sha256']={p.relative_to(path/mode).as_posix(): SnapshotAdapter.sha256(None,p) for p in (path/mode).rglob('*') if p.is_file()}
    (path/'manifest.json').write_text(json.dumps(data))


def test_core_is_copied_and_inherited():
    for method in ('capture','accept','repeat','cleanup','_review_files','_review_diff','_image_compare_html'):
        assert getattr(SnapshotAdapter,method) is getattr(BaselineRunner,method)
    origin=json.loads((Path(__file__).parents[1]/'docs/SNAPSHOT_SOURCE.json').read_text())
    assert len(origin['files'])==4
    assert 'for label, mode_config in self.run_modes.items()' in inspect.getsource(BaselineRunner.capture)


def test_registry_and_defaults(project):
    report=load_reports(project)[0]
    assert effective_parameters(report)=={'VALUE':40}
    assert effective_parameters(report,'earlier')=={'VALUE':41}
    adapter,run=capture(project)
    assert set(adapter.verify(run)['modes'])=={'example/default','example/earlier'}
    assert (run/'preserved/inputs/inputs/data.csv').read_text()=='id\n001\n'
    assert (run/'preserved/source/config/reports.toml').exists()
    # A historical snapshot keeps its contract after the active registry changes.
    (project/'config/reports.toml').write_text(CONFIG.replace('VALUE = 40','VALUE = 99'))
    assert adapter.verify(run)['verified']


def test_adding_report_requires_only_registration_and_notebook(project):
    second=CONFIG.replace('example','second').replace('earlier = { VALUE = 41 }','later = { VALUE = 42 }')
    (project/'config/reports.toml').write_text(CONFIG+'\n'+second)
    shutil.copyfile(project/'notebooks/example.py',project/'notebooks/second.py')
    adapter,run=capture(project)
    assert set(adapter.verify(run)['modes'])=={'example/default','example/earlier','second/default','second/later'}


def test_selection_and_invalid_configuration(project):
    adapter,run=capture(project,report='example',mode='default')
    assert list(adapter.verify(run)['modes'])==['example/default']
    with pytest.raises(ValueError):
        SnapshotAdapter(project,mode='default')
    with pytest.raises(ValueError):
        SnapshotAdapter(project,report='missing')
    (project/'config/reports.toml').write_text(CONFIG.replace('VALUE = 41','TYPO = 41'))
    with pytest.raises(ValueError):
        SnapshotAdapter(project)


@pytest.mark.parametrize('fault',['input','source','artifact','notebook','missing','parameter','error'])
def test_verification_rejects_corruption(project,fault):
    adapter,run=capture(project)
    if fault=='input':
        (run/'preserved/inputs/inputs/data.csv').write_text('changed')
    elif fault=='source':
        (run/'preserved/source/notebooks/example.py').write_text('changed')
    elif fault=='artifact':
        (run/'example/default/exports/example.md').write_text('changed')
    elif fault=='missing':
        (run/'example/default/notebooks/example.ipynb').unlink()
    else:
        path=run/'example/default/notebooks/example.ipynb'
        nb=nbformat.read(path,as_version=4)
        if fault=='notebook':
            nb.cells[0].execution_count=None
        elif fault=='parameter':
            nb.metadata.papermill.parameters.VALUE=0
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


def test_cleanup_aborts_before_deleting_any_corrupt_capture(project):
    adapter,first=capture(project)
    _,second=capture(project,'second')
    (second/'synthetic-placeholder').write_text('Not an export, retained diagnostic')
    (second/'example/default/exports/example.md').write_text('corrupt')
    with pytest.raises(ValueError):
        adapter.cleanup(dry_run=False,keep=0)
    assert first.exists() and second.exists()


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
    assert 'manifest.json: inputs differs' in result['provenance_differences']


def test_unreadable_document_rejected_even_with_updated_hash(project):
    adapter,a=capture(project)
    (a/'example/default/exports/example.docx').write_bytes(b'broken document')
    refresh(a)
    with pytest.raises(ValueError,match='Unreadable'):
        adapter.verify(a)
