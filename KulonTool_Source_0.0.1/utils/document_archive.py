# -*- coding: utf-8 -*-
"""Local generated-document archive helpers.

Generated documents keep their original user-selected output path.  This module
also copies an archive under the isolated delivery files directory.
"""

import os
import re
import shutil
from typing import Dict, Mapping

from config import get_business_files_root


_INVALID_PATH_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_folder_name(value: str, fallback: str = "Unknown") -> str:
    """Return a Windows-safe folder name while keeping readable customer text."""
    text = str(value or "").strip() or fallback
    text = _INVALID_PATH_CHARS.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:120] or fallback


def archive_document_files(
    doc_type: str,
    customer: str,
    files: Mapping[str, str],
) -> Dict[str, str]:
    """Copy generated files into the local delivery archive.

    Args:
        doc_type: Human-readable document category folder, e.g. "Quotation".
        customer: Customer folder name.
        files: Mapping from record field key to generated source file path.

    Returns:
        Dict with keys like ``archive_docx_path`` and ``archive_pdf_path`` for
        successfully copied files. Failures are non-fatal and are reported in
        ``archive_error`` so document generation itself is not blocked.
    """
    result: Dict[str, str] = {}
    try:
        root = get_business_files_root()
        if not root:
            return result

        target_dir = os.path.join(
            root,
            safe_folder_name(customer),
            safe_folder_name(doc_type),
        )
        os.makedirs(target_dir, exist_ok=True)

        for key, src in (files or {}).items():
            if not src or not os.path.isfile(src):
                continue
            filename = os.path.basename(src)
            if not filename:
                continue
            dest = os.path.join(target_dir, filename)
            if os.path.abspath(src) != os.path.abspath(dest):
                shutil.copy2(src, dest)
            result[f"archive_{key}_path"] = dest
    except Exception as exc:
        result["archive_error"] = str(exc)
    return result
