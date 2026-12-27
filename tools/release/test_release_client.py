import hashlib
import ast
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import release_client as release


def meta(sequence=35, sha='a'*64, size=3):
    return {'format':1,'sequence':sequence,'version':f'0.0.3-server-candidate{sequence}',
            'sha256':sha,'size':size,'compatibility':'departments-v1'}


class ReleaseTests(unittest.TestCase):
    def test_backend_only_cutover_keeps_client_feed(self):
        commit = 'a'*40
        source = b'reviewed backend source'
        feed = {'sequence': 128}
        previous = {'backend': '/old', 'commit': 'b'*40, 'feed': feed}
        active = {'backend': '/new', 'commit': commit, 'feed': feed}
        job = (Path('job.json'), {'target': '/new', 'files': [
            {'path': 'server_entry.py', 'sha256': hashlib.sha256(source).hexdigest()}
        ]})
        with tempfile.TemporaryDirectory() as tmp, patch.object(release, 'WORK', Path(tmp)), \
                patch.object(release.subprocess, 'check_output', return_value=source), \
                patch.object(release, 'remote_state', side_effect=[previous, previous, active]) as states, \
                patch.object(release, 'stage_backend') as stage, \
                patch.object(release.Pipeline, 'job_step', autospec=True) as step:
            self.assertEqual(release.backend_only(SimpleNamespace(mode='publish', manifest=None,
                             client_baseline=None), commit, job), 0)
            result = json.loads(next(Path(tmp).rglob('result.json')).read_text(encoding='utf-8'))
        self.assertEqual(result['status'], 'backend-published-and-verified')
        self.assertFalse(result['published'])
        self.assertEqual([call.args[-1] for call in step.call_args_list], ['cutover', 'verify'])
        self.assertEqual([call.args[1] for call in states.call_args_list],
                         ['inventory', 'backend-preflight', 'post-health'])
        stage.assert_called_once()

    def test_versions_must_match_all_three_files(self):
        with patch.object(release, 'git', side_effect=["'0.0.3-server-candidate35'"]*3):
            self.assertEqual(release.version_at('a'*40), 35)
        with patch.object(release, 'git', side_effect=["'0.0.3-server-candidate35'", "'0.0.3-server-candidate34'", "'0.0.3-server-candidate35'"]):
            with self.assertRaisesRegex(ValueError, 'metadata differs'):
                release.version_at('a'*40)

    def test_client_layout_change_passes_but_shared_backend_changes_are_caught(self):
        paths=['core/pi_word_generator.py','ui/pi_tab_component.py','modules/private_development/web/view.js',
               'modules/private_development/research.py','utils/fumamx_client.py','core/permissions.py']
        with patch.object(release, 'git', return_value='\n'.join('KulonTool_Source_0.0.1/'+p for p in paths)):
            self.assertEqual(release.backend_changes('a','b'), paths[3:])

    def test_path_outside_build_area_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'allowed').mkdir();other=root/'other';other.write_text('x')
            with self.assertRaisesRegex(ValueError,'outside'):
                release.checked_file(other,root/'allowed')

    def test_extension_manifest_requires_server_deployment_but_page_edits_do_not(self):
        paths = ['modules/extensions/hr/performance/page.py', 'ui/extension_modules.py',
                 'modules/extensions/hr/performance/manifest.json', 'core/extension_modules.py']
        with patch.object(release, 'git', return_value='\n'.join('KulonTool_Source_0.0.1/' + p for p in paths)):
            self.assertEqual(release.backend_changes('a', 'b'), paths[2:])

    def manifest(self, root):
        build=root/'candidate-builds'/'build';build.mkdir(parents=True)
        outputs=[]
        for name in ('package.zip','installer.exe'):
            p=build/name;p.write_bytes(b'synthetic')
            outputs.append({'path':str(p),'sha256':release.digest(p)})
        data={'commit':'a'*40,'version':'0.0.3-server-candidate35',
              **{k:True for k in release.FLAGS},'executed':False,
              'checks':{'service_modules_absent':True},'outputs':outputs}
        p=build/'build-manifest.json';p.write_text(json.dumps(data));return p,data

    def test_reused_manifest_hashes_are_verified_before_any_upload(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(release,'WORK',Path(tmp)):
            p,data=self.manifest(Path(tmp))
            _,package,result=release.verify_manifest(p,'a'*40,35)
            self.assertEqual(result['sha256'],release.digest(package))
            package.write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError,'hash mismatch'):
                release.verify_manifest(p,'a'*40,35)

    def test_failed_or_wrong_source_build_cannot_publish(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(release,'WORK',Path(tmp)):
            p,data=self.manifest(Path(tmp));data['packaged_python_import']=False;p.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'required build check'):
                release.verify_manifest(p,'a'*40,35)
            with self.assertRaisesRegex(ValueError,'source/version'):
                release.verify_manifest(p,'b'*40,35)

    def test_all_generated_remote_python_is_valid_without_running_it(self):
        scripts=[release.inventory_script(),release.publish_script(meta(34),meta(),'/opt/kulontool-isolated/releases/test','/tmp/test.zip','test',False),
                 release.publish_script(meta(34),meta(),'/opt/kulontool-isolated/releases/test','/tmp/test.zip','test',True),
                 release.prune_script(meta(),meta(34),'test')]
        for script in scripts:
            code=script.split("python3 - <<'PY'\n",1)[1].rsplit('\nPY\n',1)[0]
            ast.parse(code)

    def execute_fixture(self, script, root):
        code=script.split("python3 - <<'PY'\n",1)[1].rsplit('\nPY\n',1)[0]
        code=code.replace('/var/lib/kulontool-client-updates',str(root).replace('\\','/'))
        namespace={}
        fake_fcntl=SimpleNamespace(LOCK_EX=1,flock=lambda *_:None)
        try:
            with patch.dict(sys.modules,{'fcntl':fake_fcntl}):exec(compile(code,'fixture','exec'),namespace)
        finally:
            if 'lock' in namespace:namespace['lock'].close()

    def test_changed_feed_stops_before_artifact_or_pointer_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);latest=root/'latest.json';latest.write_text(json.dumps(meta(36)))
            before=latest.read_bytes()
            script=release.publish_script(meta(34),meta(),'/does/not/matter','/missing.zip','test',True)
            with self.assertRaisesRegex(AssertionError,'Feed changed'):
                self.execute_fixture(script,root)
            self.assertEqual(latest.read_bytes(),before)
            self.assertFalse((root/'latest.before-test.json').exists())

    def test_retention_never_deletes_when_a_retained_package_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'artifacts').mkdir();(root/'latest.json').write_text(json.dumps(meta()))
            old=root/'artifacts'/('b'*64+'.zip');old.write_bytes(b'old')
            with self.assertRaises(AssertionError):self.execute_fixture(release.prune_script(meta(),meta(34),'test'),root)
            self.assertTrue(old.exists())

    def test_retention_keeps_two_verified_packages_and_records_deleted_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);artifacts=root/'artifacts';artifacts.mkdir()
            current=artifacts/'temp';current.write_bytes(b'current');current_meta=meta(35,release.digest(current),7);current.rename(artifacts/(current_meta['sha256']+'.zip'))
            previous=artifacts/'temp';previous.write_bytes(b'previous');previous_meta=meta(34,release.digest(previous),8);previous.rename(artifacts/(previous_meta['sha256']+'.zip'))
            old=artifacts/('c'*64+'.zip');old.write_bytes(b'old');(root/'latest.json').write_text(json.dumps(current_meta))
            self.execute_fixture(release.prune_script(current_meta,previous_meta,'test'),root)
            self.assertEqual(len(list(artifacts.iterdir())),2)
            self.assertFalse(old.exists());self.assertTrue((root/'retention-test.json').exists())

    def test_plan_does_not_create_logs_or_call_network_build_or_ssh(self):
        with patch.object(release,'git',return_value='a'*40),patch.object(release,'version_at',return_value=35),\
             patch.object(release,'Pipeline') as pipeline,patch.object(release.subprocess,'run') as run:
            self.assertEqual(release.main(['--mode','plan']),0)
            pipeline.assert_not_called();run.assert_not_called()

    def test_backend_job_rejects_changed_script_and_wrong_commit(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(release,'WORK',Path(tmp)):
            root=Path(tmp);script=root/'step.sh';script.write_text('echo synthetic\n')
            row={'file':script.name,'sha256':release.digest(script)}
            data={'format':1,'commit':'a'*40,'target':'/opt/kulontool-isolated/releases/example',
                  'base':'/opt/kulontool-isolated/releases/previous','files':[{'path':'utils/test.py','sha256':'c'*64}],
                  'stage':row,'cutover':row,'verify':row,'uploads':[]}
            job=root/'backend-job.json';job.write_text(json.dumps(data))
            self.assertTrue(release.backend_job(job,'a'*40))
            with self.assertRaisesRegex(ValueError,'source'):release.backend_job(job,'b'*40)
            script.write_text('changed')
            with self.assertRaisesRegex(ValueError,'hash mismatch'):release.backend_job(job,'a'*40)

    def test_backend_job_guards_new_files_on_named_baseline(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(release,'WORK',Path(tmp)):
            root=Path(tmp); script=root/'step.sh'; script.write_text('echo synthetic\n')
            row={'file':script.name,'sha256':release.digest(script)}
            data={'format':1,'commit':'a'*40,'base_commit':'b'*40,
                  'target':'/opt/kulontool-isolated/releases/new',
                  'base':'/opt/kulontool-isolated/releases/named-baseline',
                  'files':[{'path':'modules/procurement/service.py','sha256':'c'*64,
                            'base_sha256':None}],
                  'stage':row,'cutover':row,'verify':row,'uploads':[]}
            job=root/'backend-job.json'; job.write_text(json.dumps(data))
            with patch.object(release,'git',return_value='b'*40):
                self.assertTrue(release.backend_job(job,'a'*40))
            self.assertIn('Backend baseline expected an absent file',
                          release.inventory_script((job,data)))

    def test_backend_publish_requires_stop_writing_before_network_or_build(self):
        with patch.object(release,'git',side_effect=['a'*40,'']),patch.object(release,'version_at',return_value=35),\
             patch.object(release,'backend_job',return_value=(Path('job'),{})),\
             patch.object(release,'PYTHON',Path(sys.executable)),patch.object(release,'Pipeline') as pipeline:
            with self.assertRaisesRegex(ValueError,'stop-writing'):
                release.main(['--mode','publish','--backend-job','job'])
            pipeline.assert_not_called()

    def test_uncertain_cutover_or_publish_is_not_reported_as_unchanged(self):
        self.assertEqual(release.failure_status({}), 'stopped-before-publication')
        self.assertEqual(release.failure_status({'backend_cutover_started':True}), 'backend-cutover-outcome-unknown')
        self.assertEqual(release.failure_status({'publication_outcome_unknown':True}), 'publication-outcome-unknown')
        self.assertEqual(release.failure_status({'published':True}), 'failed-after-publication')

    def test_same_version_with_changed_application_source_must_not_be_silently_skipped(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(release,'WORK',Path(tmp)):
            p,data=self.manifest(Path(tmp))
            live=meta(35,data['outputs'][0]['sha256'])
            with patch.object(release,'git',return_value='KulonTool_Source_0.0.1/core/pi_word_generator.py'):
                with self.assertRaisesRegex(ValueError,'increment the version'):
                    release.check_already_current(live,'b'*40)


if __name__=='__main__':unittest.main()
