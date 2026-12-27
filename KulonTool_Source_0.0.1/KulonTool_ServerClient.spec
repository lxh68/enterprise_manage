# Separate HTTPS desktop candidate; no runnable local service entry is bundled.
import ssl
import sys
import os
from pathlib import Path
email_site = Path(os.environ['KULONTOOL_EMAIL_BUILD_SITE'])
sys.path.insert(0, str(email_site))
from PyInstaller.utils.hooks import collect_all, collect_submodules
from core.extension_modules import manifests
extension_manifests = manifests()
extension_hidden = collect_submodules('modules.extensions', filter=lambda name: '.tests' not in name)
extension_datas = [(str(p), str(p.parent)) for p in Path('modules/extensions').rglob('*')
                   if p.is_file() and (p.name == 'manifest.json' or 'assets' in p.parts)]
email_datas, email_binaries, email_hidden = collect_all('tkwry')
email_datas += [(str(p), str(p.parent)) for p in Path('modules/email').rglob('*')
                if p.is_file() and p.suffix in {'.js', '.mjs', '.css', '.html', '.LICENSE'}
                and p.name != 'demo_worker.mjs']
email_datas += [('runtime/email/node.exe', 'runtime/email'),
                ('runtime/email/LICENSE-NODE.txt', 'runtime/email')]
email_datas += [(str(p), str(p.parent)) for p in Path('modules/private_development/web').rglob('*')
                if p.is_file() and p.suffix in {'.js', '.css', '.html', '.LICENSE', '.json'}]
email_datas += [(str(p), str(p.parent)) for p in Path('modules/bulletin/web').rglob('*')
                if p.is_file() and p.suffix in {'.js', '.css', '.html', '.LICENSE'}]
policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
email_datas += [(str(p), str(p.parent)) for p in Path('modules/marketing/web').rglob('*')
                if p.is_file() and p.name != 'email-demo-handoff.js' and p.suffix in {'.js', '.css', '.html'}]
email_datas += [(str(p), str(p.parent)) for domain in ('procurement', 'logistics')
                for p in Path(f'modules/{domain}/web/dist').rglob('*')
                if p.is_file() and p.suffix in {'.js', '.css', '.html', '.svg', '.ttf'}]
email_datas += [('modules/procurement/frontend/src/assets/kulon-logo.png', 'modules/procurement/frontend/src/assets')]
ssl_resources = [(str(policy), '.')] if policy.is_file() else []
a = Analysis(['client_entry.py'], pathex=['.', str(email_site)], binaries=email_binaries,
    datas=[('templates','templates'),('assets','assets'),('themes','themes'),('data','data')] + ssl_resources + email_datas + extension_datas,
    hiddenimports=email_hidden + extension_hidden, hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['numpy','pandas','scipy','pyarrow','numba','llvmlite','pytest','IPython','ipykernel','jupyter','zmq','matplotlib','sklearn','tkinterweb',
              'controlled_entry','server_entry','controlled.authority','controlled.products','controlled.departments','controlled.module_catalog','controlled.http_server','controlled.service_http',
              'controlled.fumamx_service','controlled.service_credentials','controlled.linux_credentials','controlled.write_receipts','controlled.cipl_archive',
              'controlled.bug_tickets','controlled.bug_admin_page','controlled.email_service','controlled.email_setup',
              'modules.email.demo_server', 'controlled.marketing_service', 'modules.marketing.service',
              'modules.marketing.reminders', 'modules.marketing.retrieval', 'modules.marketing.collection', 'modules.marketing.email_copy',
              'modules.marketing.demo_email_host', 'controlled.private_development',
              'controlled.bulletin_service',
              'modules.private_development.research', 'modules.private_development.store',
              'modules.private_development.followup', 'modules.private_development.status_sync',
              'controlled.work_analytics', 'modules.procurement.service', 'modules.procurement.repository',
              'modules.logistics.service', 'modules.logistics.workbench', 'modules.logistics.repository',
              'modules.logistics.dispatch', 'modules.logistics.shipments', 'modules.logistics.receiving', 'modules.logistics.inquiries', 'modules.logistics.queries',
              'modules.logistics.quotations', 'modules.logistics.attachments', 'modules.logistics.validation',
              'modules.procurement.migrations', 'modules.procurement.integrations'],
    noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='KulonTool', debug=False,
    bootloader_ignore_signals=False, strip=False, upx=True, console=False,
    disable_windowed_traceback=False, argv_emulation=False, target_arch=None,
    codesign_identity=None, entitlements_file=None, icon=['assets\\icon_logo\\Logo.ico'])
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=True, upx_exclude=[], name='KulonTool')
