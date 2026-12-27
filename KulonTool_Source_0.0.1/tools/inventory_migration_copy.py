"""Read-only inventory of explicit LOCAL COPIES; never imports the application.

Rejects T:/UNC/linked roots. Does not copy, initialize, migrate or repair data.
Report includes private filenames and hashes, but never JSON field values/secrets.
"""
import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path
import stat
import tempfile

OLD_FILES = r'T:\公司共享文件\软件和工具\KulonTool_Files'
KNOWN = {'users.json', 'users.json.state', 'operators.json', 'quotations.json',
         'order.json', 'freight_inquiries.json', 'freight_rates.json', 'config.json',
         'products_backen.json'}
REVIEW = {'clients.json', 'products.json', 'cipl_records.json', 'cipl_archives.json'}
MAX_JSON = 16 * 1024 * 1024


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def local(value):
    raw = os.fspath(value)
    if ntpath.splitdrive(raw)[0].upper() == 'T:' or raw.startswith(('\\\\', '//')):
        raise ValueError('Only local copies accepted')
    p = Path(raw)
    if not p.is_absolute() or '..' in p.parts or p == Path(p.anchor):
        raise ValueError('Explicit local non-root path required')
    for part in (p, *p.parents):
        try:
            if linked(part.lstat()):
                raise ValueError('Linked paths refused')
        except FileNotFoundError:
            continue
    return p


def decode(raw):
    def pairs(items):
        d = {}
        for k, v in items:
            if k in d:
                raise ValueError('Duplicate JSON key')
            d[k] = v
        return d
    def invalid(value):
        raise ValueError('Nonfinite JSON number')
    return json.loads(raw.decode('utf-8-sig'), object_pairs_hook=pairs, parse_constant=invalid)


def scan(root, label, issues):
    files, stack = [], [root]
    while stack:
        folder = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            issues.append({'code': 'unreadable_directory', 'area': label, 'path': folder.relative_to(root).as_posix()})
            continue
        for entry in entries:
            p = Path(entry.path); name = p.relative_to(root).as_posix()
            try:
                before = p.lstat()
                if linked(before) or (stat.S_ISREG(before.st_mode) and before.st_nlink != 1):
                    issues.append({'code': 'linked_entry', 'area': label, 'path': name}); continue
                if stat.S_ISDIR(before.st_mode):
                    stack.append(p); continue
                if not stat.S_ISREG(before.st_mode):
                    issues.append({'code': 'unsupported_entry', 'area': label, 'path': name}); continue
                sha = hashlib.sha256()
                with p.open('rb') as f:
                    for block in iter(lambda: f.read(1024 * 1024), b''):
                        sha.update(block)
                after = p.lstat()
                if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
                    issues.append({'code': 'changed_during_hash', 'area': label, 'path': name})
                files.append({'path': name, 'bytes': before.st_size, 'mtime_ns': before.st_mtime_ns, 'sha256': sha.hexdigest()})
            except OSError:
                issues.append({'code': 'unreadable_file', 'area': label, 'path': name})
    return sorted(files, key=lambda r: r['path'])


def inventory(data_copy, files_copy):
    data, archive = local(data_copy), local(files_copy)
    if not data.is_dir() or not archive.is_dir() or data == archive or data in archive.parents or archive in data.parents:
        raise ValueError('Two separate existing copy directories required')
    issues = []
    manifests = {'data': scan(data, 'data', issues), 'files': scan(archive, 'files', issues)}
    archive_map = {}
    for row in manifests['files']:
        archive_map.setdefault(row['path'].replace('/', '\\').casefold(), []).append(row)
    datasets, references = [], []
    for meta in manifests['data']:
        name = meta['path'].casefold()
        if '/' in name or name not in KNOWN | REVIEW:
            continue
        if name in REVIEW:
            issues.append({'code': 'dataset_needs_compatibility_review', 'path': meta['path']})
            continue
        if meta['bytes'] > MAX_JSON:
            issues.append({'code': 'json_exceeds_inventory_limit', 'path': meta['path']}); continue
        try:
            raw = (data / meta['path']).read_bytes()
            if hashlib.sha256(raw).hexdigest() != meta['sha256']:
                issues.append({'code': 'changed_before_parse', 'path': meta['path']}); continue
            value = decode(raw)
        except (OSError, ValueError, UnicodeError):
            issues.append({'code': 'invalid_json', 'path': meta['path']}); continue
        keys = {'users.json': 'users', 'operators.json': 'operators', 'quotations.json': 'quotations',
                'order.json': 'orders', 'freight_inquiries.json': 'inquiries', 'products_backen.json': 'products'}
        summary = {'path': meta['path'], 'shape': 'object' if isinstance(value, dict) else 'other'}
        key = keys.get(name)
        if key:
            rows = value.get(key) if isinstance(value, dict) else None
            if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
                issues.append({'code': 'unknown_dataset_shape', 'path': meta['path']})
            else:
                summary['records'] = len(rows)
                seen = {}
                for i, row in enumerate(rows):
                    identity = (row.get('invoice') or {}).get('invoice_no') if name == 'order.json' and isinstance(row.get('invoice'), dict) else row.get({'users.json':'username', 'operators.json':'username', 'quotations.json':'quote_no', 'freight_inquiries.json':'id', 'products_backen.json':'name'}.get(name, ''))
                    if not isinstance(identity, str) or not identity.strip():
                        issues.append({'code':'missing_record_identity','path':meta['path'],'row':i})
                    elif identity.strip().casefold() in seen:
                        issues.append({'code':'duplicate_record_identity','path':meta['path'],'rows':[seen[identity.strip().casefold()],i]})
                    else:
                        seen[identity.strip().casefold()] = i
                    if name in ('quotations.json', 'order.json', 'freight_inquiries.json') and (not isinstance(row.get('created_by'), str) or not row['created_by'].strip()):
                        issues.append({'code':'owner_needs_review','path':meta['path'],'row':i})
                    for field, ref in row.items():
                        if field.endswith('_path') and isinstance(ref, str) and ref:
                            item = {'dataset':meta['path'],'row':i,'field':field}
                            prefix = OLD_FILES + '\\'
                            if '..' in ref.replace('/', '\\').split('\\') or not ref.replace('/', '\\').casefold().startswith(prefix.casefold()):
                                item['status']='outside_confirmed_archive_root'
                            else:
                                relative = ref.replace('/', '\\')[len(prefix):]
                                matches = archive_map.get(relative.casefold(), [])
                                item['status'] = 'found' if len(matches)==1 else 'missing' if not matches else 'ambiguous_case'
                                if len(matches)==1: item['copy_path']=matches[0]['path']; item['sha256']=matches[0]['sha256']
                            references.append(item)
                            if item['status']!='found': issues.append({'code':'attachment_'+item['status'],'path':meta['path'],'row':i,'field':field})
        elif not isinstance(value, dict):
            issues.append({'code':'unknown_dataset_shape','path':meta['path']})
        if name == 'users.json.state' and (not isinstance(value, dict) or type(value.get('initialized')) is not bool):
            issues.append({'code':'unknown_account_lifecycle','path':meta['path']})
        datasets.append(summary)
    names = {r['path'].casefold() for r in manifests['data']}
    for name in ('users.json', 'users.json.state'):
        if name not in names: issues.append({'code':'missing_account_file','path':name})
    return {'format':1,'scope':'local-copy-readonly-inventory','migration_ready':False,
            'source_copy_paths':{'data':str(data),'files':str(archive)},'manifests':manifests,
            'file_count':sum(len(v) for v in manifests.values()),
            'total_bytes':sum(r['bytes'] for v in manifests.values() for r in v),
            'datasets':datasets,'attachment_references':references,'issues':issues,
            'unclassified_data_files':[r['path'] for r in manifests['data'] if r['path'].casefold() not in KNOWN | REVIEW],
            'not_verified':['account authentication/password compatibility','amount semantics','PI/quote relationships',
                            'complete snapshot consistency','migration or cutover','external credentials','Windows ACLs']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-copy', required=True); p.add_argument('--files-copy', required=True); p.add_argument('--output', required=True)
    args = p.parse_args()
    try:
        destination = local(args.output); data = local(args.data_copy); files = local(args.files_copy)
        if destination.exists() or any(root==destination or root in destination.parents for root in (data, files)):
            raise ValueError('New report outside copies required')
        if not destination.parent.is_dir(): raise ValueError('Existing private output directory required')
        report = inventory(data, files)
        fd, name = tempfile.mkstemp(prefix='.inventory-', dir=destination.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(report, f, ensure_ascii=False, indent=2); f.flush(); os.fsync(f.fileno())
            os.link(name, destination)
        finally:
            Path(name).unlink(missing_ok=True)
        print(json.dumps({'report_created':True,'files':report['file_count'],'issues':len(report['issues']),'migration_ready':False}))
        return 2 if report['issues'] else 0
    except (OSError, ValueError):
        print('Inventory refused or unconfirmed; preserve copies and existing reports.')
        return 1


if __name__ == '__main__': raise SystemExit(main())
