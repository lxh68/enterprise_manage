"""Shared document paths are client-side file links, never service uploads."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from controlled.client import Client
from core import document_access
from ui.personal_preferences import validate_output_directory


SHARED_FILES = [r'T:\业务单据\PI-001.docx', r'Z:\业务单据\PI-001.docx',
                r'\\fileserver\sales\业务单据\PI-001.docx']


@pytest.mark.parametrize('filename', SHARED_FILES)
def test_shared_directory_can_be_selected_in_server_client(monkeypatch, filename):
    monkeypatch.setenv('KULONTOOL_CLIENT_EDITION', 'server')
    directory = str(Path(filename).parent)
    monkeypatch.setattr('ui.personal_preferences.os.path.isdir', lambda path: path == directory)
    assert validate_output_directory(directory) == directory


def test_unavailable_directory_is_rejected(tmp_path):
    with pytest.raises(ValueError, match='已存在'):
        validate_output_directory(str(tmp_path / 'missing'))


@pytest.mark.parametrize('filename', SHARED_FILES)
@pytest.mark.parametrize('kind,row', [
    ('orders', {'invoice': {'invoice_no': 'PI-001'}}),
    ('quotations', {'quote_no': 'Q-001'}),
])
def test_shared_links_survive_save_and_reload_without_upload(monkeypatch, filename, kind, row):
    stored = {}

    def transport(operation, body, _token):
        if operation == 'write_once':
            stored.update(deepcopy(body))
            return {'operation_id': body['operation_id'], 'revision': 2}
        assert operation == 'read'
        return {'document': stored['document'], 'revision': 2}

    client = Client('http://127.0.0.1', transport=transport, local_documents=True)
    client.revisions[kind] = 1
    monkeypatch.setattr(client, '_collection', lambda _filename: kind)
    monkeypatch.setattr(client, '_remember_links', client.document_links.update)
    monkeypatch.setattr(client, '_local_links', lambda: client.document_links)
    # Synthetic share names need no live SMB server to test the protocol.
    monkeypatch.setattr(Path, 'resolve', lambda path: path)
    record = dict(row, created_by='sales', docx_path=filename)
    assert client.save('history.json', {kind: [record]})
    saved = stored['document'][kind][0]
    assert 'docx_path' not in saved
    assert '_service_uploads' not in saved
    reloaded = client.load('history.json', {})[kind][0]
    assert reloaded['docx_path'] == str(Path(filename))


@pytest.mark.parametrize('filename', SHARED_FILES)
def test_shared_output_still_checks_document_ownership(monkeypatch, filename):
    client = Client('http://127.0.0.1', local_documents=True)
    monkeypatch.setattr('controlled.client.client_mode', lambda: True)
    monkeypatch.setattr('controlled.client.get_client', lambda: client)
    perm = SimpleNamespace(username='sales', role='salesperson')
    records = []
    monkeypatch.setattr(document_access, 'load_documents', lambda *_args: ({}, records))
    monkeypatch.setattr(document_access.os.path, 'exists', lambda _path: False)
    document_access.authorize_output_path(filename, perm, 'orders', 'quotes')
    records.append({'created_by': 'other', 'invoice': {'invoice_no': 'PI-001'},
                    'docx_path': filename})
    with pytest.raises(document_access.DocumentAccessError, match='其他员工'):
        document_access.authorize_output_path(filename, perm, 'orders', 'quotes')
