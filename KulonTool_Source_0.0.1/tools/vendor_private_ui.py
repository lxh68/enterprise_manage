"""Fetch pinned public UI distributions, verify npm integrity, retain licenses.

No package installation or runtime CDN access. Compile the trusted view template
once with the matching Vue compiler; ship the runtime-only Vue distribution.
"""
from pathlib import Path
import base64
import hashlib
import io
import json
import tarfile
import urllib.request

PACKAGES = {
    'vue': ('3.5.44', {'dist/vue.runtime.global.prod.js': 'vue.runtime.global.prod.js', 'LICENSE': 'vue.LICENSE'}),
    'element-plus': ('2.14.7', {'dist/index.full.min.js': 'element-plus.min.js',
                             'dist/index.css': 'element-plus.css',
                             'dist/locale/zh-cn.min.js': 'element-plus.zh-cn.js', 'LICENSE': 'element-plus.LICENSE'}),
}


def main():
    source = Path(__file__).resolve().parents[1]
    vendor = source/'modules/private_development/web/vendor'
    compiler = source.parent/'docs/handover-audit/stage3-workspace/private-web-20261030/vue.compiler.global.prod.js'
    vendor.mkdir(parents=True, exist_ok=True); compiler.parent.mkdir(parents=True, exist_ok=True)
    manifest = {'format': 1, 'runtime_network': False, 'packages': []}
    for name, (version, files) in PACKAGES.items():
        url = f'https://registry.npmjs.org/{name}/{version}'
        metadata = json.load(urllib.request.urlopen(url, timeout=30))
        assert metadata['name'] == name and metadata['version'] == version and metadata['license'] == 'MIT'
        tar_url = metadata['dist']['tarball']
        assert tar_url.startswith(f'https://registry.npmjs.org/{name}/-/')
        raw = urllib.request.urlopen(tar_url, timeout=60).read()
        integrity = 'sha512-'+base64.b64encode(hashlib.sha512(raw).digest()).decode()
        assert integrity == metadata['dist']['integrity'], 'npm archive integrity mismatch'
        entries = []
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
            for member, destination in files.items():
                content = archive.extractfile('package/'+member).read()
                (vendor/destination).write_bytes(content)
                entries.append({'file': destination, 'sha256': hashlib.sha256(content).hexdigest()})
            if name == 'vue':
                compiler.write_bytes(archive.extractfile('package/dist/vue.global.prod.js').read())
        manifest['packages'].append({'name': name, 'version': version, 'license': 'MIT',
                                    'source': tar_url, 'integrity': integrity, 'files': entries})
    (vendor/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'vendored': [{'name': p['name'], 'version': p['version']} for p in manifest['packages']],
                      'installed_packages': False, 'compiler': str(compiler)}))


if __name__ == '__main__':
    main()
