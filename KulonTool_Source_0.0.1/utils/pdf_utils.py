# -*- coding: utf-8 -*-
"""PDF 处理工具：Word转PDF、PDF拼接。"""

import os
from typing import Optional, List


def convert_word_to_pdf(docx_path: str, pdf_path: Optional[str] = None) -> Optional[str]:
    """
    把 .docx 导出为 PDF。优先使用 Microsoft Word，次选 WPS 文字。
    
    Args:
        docx_path: Word 文档路径
        pdf_path: 输出 PDF 路径（不传则自动生成同名 .pdf）
    
    Returns:
        成功返回 PDF 路径，失败返回 None
    """
    if not os.path.isfile(docx_path):
        return None
    if not pdf_path:
        pdf_path = os.path.splitext(docx_path)[0] + ".pdf"
    
    abs_docx = os.path.abspath(docx_path)
    abs_pdf = os.path.abspath(pdf_path)
    
    # 1. 尝试 Microsoft Word
    result = _export_with_word(abs_docx, abs_pdf)
    if result:
        return result
    
    # 2. 尝试 WPS 文字
    result = _export_with_wps_word(abs_docx, abs_pdf)
    if result:
        return result
    
    return None


def _export_with_word(docx_path: str, pdf_path: str) -> Optional[str]:
    """通过 Microsoft Word COM 导出 PDF"""
    try:
        import win32com.client as win32
        import pythoncom
    except ImportError:
        return None
    
    try:
        pythoncom.CoInitialize()
        word = win32.gencache.EnsureDispatch("Word.Application")
        word.Visible = False
        doc = word.Documents.Open(docx_path)
        doc.SaveAs(pdf_path, FileFormat=17)  # wdFormatPDF = 17
        doc.Close(False)
        word.Quit()
        pythoncom.CoUninitialize()
        return pdf_path if os.path.exists(pdf_path) else None
    except Exception:
        return None


def _export_with_wps_word(docx_path: str, pdf_path: str) -> Optional[str]:
    """通过 WPS 文字 COM 导出 PDF"""
    try:
        import win32com.client as win32
        import pythoncom
    except ImportError:
        return None
    
    try:
        pythoncom.CoInitialize()
        wps = win32.gencache.EnsureDispatch("WPS.Application")
        wps.Visible = False
        doc = wps.Documents.Open(docx_path)
        doc.ExportAsFixedFormat(pdf_path, ExportFormat=17)  # wdFormatPDF = 17
        doc.Close(False)
        wps.Quit()
        pythoncom.CoUninitialize()
        return pdf_path if os.path.exists(pdf_path) else None
    except Exception:
        return None


def merge_pdfs(input_paths: List[str], output_path: str) -> bool:
    """
    合并多个 PDF 文件为一个。

    Args:
        input_paths: 输入 PDF 路径列表（按顺序拼接）
        output_path: 输出 PDF 路径

    Returns:
        成功返回 True，失败返回 False
    """
    try:
        from pypdf import PdfWriter, PdfReader
        merger_lib = "pypdf"
    except ImportError:
        try:
            from PyPDF2 import PdfWriter, PdfReader
            merger_lib = "PyPDF2"
        except ImportError:
            print("[ERROR] merge_pdfs: 未安装pypdf或PyPDF2库")
            return False

    print(f"[DEBUG] merge_pdfs: 使用{merger_lib}库拼接PDF")

    try:
        writer = PdfWriter()
        for i, path in enumerate(input_paths):
            if not os.path.exists(path):
                print(f"[ERROR] merge_pdfs: 文件不存在 [{i}]: {path}")
                return False

            print(f"[DEBUG] merge_pdfs: 添加文件 [{i}]: {path}")
            reader = PdfReader(path)
            for page in reader.pages:
                writer.add_page(page)

        print(f"[DEBUG] merge_pdfs: 写入输出文件: {output_path}")
        with open(output_path, "wb") as f:
            writer.write(f)

        print(f"[DEBUG] merge_pdfs: 拼接成功")
        return True
    except Exception as e:
        print(f"[ERROR] merge_pdfs: 拼接失败 - {e}")
        return False


def find_model_datasheet_pdf(model: str, datasheet_dir: str) -> Optional[str]:
    """
    查找型号对应的规格书 PDF（已下载缓存）。
    
    Args:
        model: 产品型号（如 RD-50A）
        datasheet_dir: 规格书缓存目录
    
    Returns:
        找到返回 PDF 完整路径，否则返回 None
    """
    if not os.path.isdir(datasheet_dir):
        return None

    # 规格书命名规则：{型号}.pdf（ModelSearcher._pdf_filename 生成）
    safe_model = model.replace("/", "_").replace("\\", "_")
    pdf_name = f"{safe_model}.pdf"
    pdf_path = os.path.join(datasheet_dir, pdf_name)

    # 1. 精确匹配
    if os.path.exists(pdf_path):
        return pdf_path

    # 2. 模糊匹配：移除末尾的单字母电压后缀（RD-50A -> RD-50, UHP-200A -> UHP-200）
    import re
    fuzzy_model = re.sub(r'[A-Z]$', '', safe_model)
    if fuzzy_model != safe_model:
        fuzzy_pdf = os.path.join(datasheet_dir, f"{fuzzy_model}.pdf")
        if os.path.exists(fuzzy_pdf):
            print(f"[DEBUG] 模糊匹配成功：{model} -> {fuzzy_model}.pdf")
            return fuzzy_pdf

    # 3. 移除末尾的 -数字 后缀（UHP-200-5 -> UHP-200）
    fuzzy_model2 = re.sub(r'-\d+$', '', safe_model)
    if fuzzy_model2 != safe_model and fuzzy_model2 != fuzzy_model:
        fuzzy_pdf2 = os.path.join(datasheet_dir, f"{fuzzy_model2}.pdf")
        if os.path.exists(fuzzy_pdf2):
            print(f"[DEBUG] 模糊匹配成功：{model} -> {fuzzy_model2}.pdf")
            return fuzzy_pdf2

    return None
