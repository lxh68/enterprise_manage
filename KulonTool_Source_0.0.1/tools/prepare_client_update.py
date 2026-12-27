"""Prepare a public update feed from a verified candidate build. Does not publish or run EXEs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys


def prepare(manifest_file, output):
    repo = Path(__file__).resolve().parents[2]
    builds = (repo/'docs/handover-audit/stage3-workspace/candidate-builds').resolve()
    manifest_file = Path(manifest_file).resolve()
    if not manifest_file.is_relative_to(builds):
        raise ValueError('Only an isolated candidate build manifest is accepted')
    manifest = json.loads(manifest_file.read_text(encoding='utf-8'))
    if not all(manifest.get(k) is True for k in ('packaged_python_import','source_manifest_unchanged','originals_unchanged','test2_unchanged')):
        raise ValueError('Candidate verification is incomplete')
    if manifest.get('executed') is not False or not manifest['checks'].get('updater_launcher_and_ssl_verified'):
        raise ValueError('Updater launcher verification is missing')
    portable = next(row for row in manifest['outputs'] if row['path'].endswith('.zip'))
    source = Path(portable['path']).resolve()
    if source.parent != manifest_file.parent or hashlib.sha256(source.read_bytes()).hexdigest() != portable['sha256']:
        raise ValueError('Candidate archive differs from build manifest')
    version = manifest['version']
    release = {'format':1,'sequence':int(version.rsplit('candidate',1)[1]),'version':version,
               'sha256':portable['sha256'],'size':source.stat().st_size,'compatibility':'departments-v1'}
    sys.path.insert(0,str(repo/'KulonTool_Source_0.0.1'))
    from controlled.client_updates import validate_release
    validate_release(release)
    output = Path(output).resolve(); output.mkdir(parents=True,exist_ok=False)
    artifacts = output/'artifacts'; artifacts.mkdir()
    shutil.copyfile(source,artifacts/(release['sha256']+'.zip'))
    (output/'latest.json').write_text(json.dumps(release,indent=2),encoding='utf-8')
    return release


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    print(json.dumps(prepare(args.manifest,args.output),indent=2))
