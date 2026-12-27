import importlib.util
from pathlib import Path

import pytest


def _build_module():
    path = Path(__file__).resolve().parents[1] / 'tools' / 'build_server_client.py'
    spec = importlib.util.spec_from_file_location('tested_build_server_client', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_test2_hash_pins_survive_complete_cache_cleanup(tmp_path):
    module = _build_module()
    assert module.verify_test2(tmp_path) == module.TEST2


def test_partial_test2_cache_is_rejected(tmp_path):
    module = _build_module()
    root = tmp_path / 'docs/handover-audit/stage3-workspace/candidate-builds/d475cf74dc6b-20261023T031736827307Z'
    root.mkdir(parents=True)
    (root / next(iter(module.TEST2))).write_bytes(b'incomplete')
    with pytest.raises(ValueError, match='incomplete'):
        module.verify_test2(tmp_path)


def test_acquisition_reminder_backend_is_excluded_from_client_package():
    module = _build_module()
    spec = (Path(__file__).resolve().parents[1] / 'KulonTool_ServerClient.spec').read_text(encoding='utf-8')
    assert 'modules.marketing.reminders' in module.DENIED_MODULES
    assert "'modules.marketing.reminders'" in spec
