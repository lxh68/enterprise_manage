"""Explicit trusted Node renderer port, with fixed worker and bounded concurrency."""
import json
import os
from pathlib import Path
import subprocess
import threading

from .domain import MAX_REQUEST_BYTES, EmailError, require


class NodeEmailRenderer:
    def __init__(self, node):
        self.node = Path(node).resolve()
        require(self.node.is_file(), 'existing Node runtime required', 'FEATURE_UNAVAILABLE')
        self._slots = threading.BoundedSemaphore(2)

    def __call__(self, prepared, format):
        require(format in ('png', 'eml'), 'unsupported export format')
        raw = json.dumps({'data': prepared, 'format': format}, ensure_ascii=False, allow_nan=False).encode('utf-8')
        require(len(raw) <= MAX_REQUEST_BYTES, 'export input exceeds limit')
        require(self._slots.acquire(blocking=False), 'export workers busy', 'UNAVAILABLE')
        try:
            # Do not forward unrelated API keys, application tokens or Node launch overrides.
            environment = {key: os.environ[key] for key in
                ('SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'PATH', 'NODE_EXTRA_CA_CERTS', 'SSL_CERT_FILE') if key in os.environ}
            result = subprocess.run([str(self.node), str(Path(__file__).with_name('export_worker.mjs'))],
                input=raw, capture_output=True, timeout=40, check=True, env=environment,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            require(len(result.stdout) <= 32 * 1024 * 1024, 'export exceeds limit', 'EXPORT_FAILED')
            return json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise EmailError('EXPORT_FAILED', '图片下载或渲染失败；未用占位图替代') from None
        finally:
            self._slots.release()
