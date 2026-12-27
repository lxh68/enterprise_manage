# -*- coding: utf-8 -*-
"""
报价单 Excel 模板填充与可选 PDF 导出
- 模板使用 templates/Quote Template.xlsx (5行) / Quote Template_10.xlsx (10行)
- 数据行: B5..L9 (5行版本) 或 B5..L14 (10行版本)
- C 列原本是 WPS DISPIMG 函数嵌入的图片，本工具会清空原图片改用浮动图片
- PDF 导出: 默认关闭；显式开启时优先 Excel COM, 次选 WPS COM
"""
import os
import re
from copy import copy
from typing import List, Dict, Optional

from openpyxl import load_workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.utils.units import pixels_to_EMU

from core.excel_generator import write_to_cell, sanitize_filename_component


def _clear_dispimg_formulas(sheet, photo_col: str, start_row: int, end_row: int):
    """
    清空 C 列的 WPS DISPIMG 函数（=_xlfn.DISPIMG(...)），保留单元格样式。
    """
    for row in range(start_row, end_row + 1):
        cell = sheet[f"{photo_col}{row}"]
        if cell.value and isinstance(cell.value, str) and "DISPIMG" in cell.value:
            cell.value = None


def _strip_wps_cellimages(xlsx_path: str):
    """
    生成的 xlsx 仍包含原 WPS cellimages.xml 引用（5个 ID_ 占位图），
    打开时会显示原模板的旧图片。这里用 zipfile 修剪相关文件。
    """
    import zipfile
    import shutil

    tmp_path = xlsx_path + ".tmp"
    drop_prefixes = (
        "xl/cellimages.xml",
        "xl/_rels/cellimages.xml.rels",
        "xl/media/image2.png",
        "xl/media/image3.png",
        "xl/media/image4.png",
        "xl/media/image5.png",
        "xl/media/image6.png",
    )
    try:
        with zipfile.ZipFile(xlsx_path, "r") as zin:
            names = zin.namelist()
            with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
                for name in names:
                    if name in drop_prefixes:
                        continue
                    # 过滤 [Content_Types].xml 中的 cellimages 引用
                    if name == "[Content_Types].xml":
                        content = zin.read(name).decode("utf-8")
                        content = re.sub(
                            r'<Override[^/]*PartName="/xl/cellimages\.xml"[^/]*/>',
                            "",
                            content,
                        )
                        zout.writestr(name, content)
                        continue
                    # 过滤 workbook.xml.rels 中对 cellimages 的引用
                    if name == "xl/_rels/workbook.xml.rels":
                        content = zin.read(name).decode("utf-8")
                        content = re.sub(
                            r'<Relationship[^/]*Target="cellimages\.xml"[^/]*/>',
                            "",
                            content,
                        )
                        zout.writestr(name, content)
                        continue
                    zout.writestr(name, zin.read(name))
        shutil.move(tmp_path, xlsx_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _insert_image_in_cell(sheet, image_path: str, anchor_cell: str,
                          target_width_px: int = 90, target_height_px: int = 70):
    """
    在指定单元格插入浮动图片，保持纵横比。
    """
    if not image_path or not os.path.isfile(image_path):
        return
    try:
        from PIL import Image as PILImage
        with PILImage.open(image_path) as img:
            iw, ih = img.size
        ratio = min(target_width_px / iw, target_height_px / ih)
        final_w = int(iw * ratio)
        final_h = int(ih * ratio)
    except Exception:
        final_w, final_h = target_width_px, target_height_px

    try:
        xl_img = XLImage(image_path)
        xl_img.width = final_w
        xl_img.height = final_h
        xl_img.anchor = anchor_cell
        sheet.add_image(xl_img)
    except Exception:
        # 图片插入失败不应该阻塞整个报价单生成
        pass


def populate_quotation_template(sheet, data: dict, max_rows: int = 5):
    """
    将报价单数据写入模板。
    data 结构:
    {
        "products": [
            {
                "model": "LRS-75-15V",
                "qty": 5,
                "unit_price": 7.85,
                "amount": 39.25,
                "gw": 1.38,
                "volume": 0.002,
                "lead_time": "Available Inventory",
                "image_path": "/path/to/image.png" or None
            }, ...
        ],
        "served_by": "Mr. Rick",
        "whatsapp": "+86 18157181783",
        "email": "Rick@kulon.com",
        "address_line1": "...",
        "address_line2": "..."
    }
    """
    products = data.get("products", []) or []

    # 1. 清掉模板中 C5..C9 (或 C14) 原 DISPIMG 公式
    photo_start = 5
    photo_end = photo_start + max_rows - 1
    _clear_dispimg_formulas(sheet, "C", photo_start, photo_end)

    # 2. 写入产品行
    total_qty = 0
    total_amount = 0.0
    total_gw = 0.0
    total_vol = 0.0

    for i in range(max_rows):
        row_num = photo_start + i  # 5,6,7,...
        if i < len(products):
            p = products[i]
            qty = float(p.get("qty") or 0)
            price = float(p.get("unit_price") or 0)
            amount = float(p.get("amount") or (qty * price))
            gw = float(p.get("gw") or 0)
            vol = float(p.get("volume") or 0)

            write_to_cell(sheet, f"B{row_num}", i + 1)
            # C列图片单独插入
            write_to_cell(sheet, f"D{row_num}", p.get("model", ""))
            write_to_cell(sheet, f"E{row_num}", p.get("brand", "MEANWELL POWER SUPPLY"))
            write_to_cell(sheet, f"F{row_num}", int(qty) if qty.is_integer() else qty)
            write_to_cell(sheet, f"G{row_num}", "pcs")
            write_to_cell(sheet, f"H{row_num}", round(price, 3))
            write_to_cell(sheet, f"I{row_num}", round(amount, 2))
            write_to_cell(sheet, f"J{row_num}", round(gw, 2))
            write_to_cell(sheet, f"K{row_num}", round(vol, 3))
            write_to_cell(sheet, f"L{row_num}", p.get("lead_time", "Available Inventory"))

            # 插入图片（如果有）
            image_path = p.get("image_path")
            if image_path and os.path.isfile(image_path):
                _insert_image_in_cell(sheet, image_path, f"C{row_num}")

            total_qty += qty
            total_amount += amount
            total_gw += gw
            total_vol += vol
        else:
            # 清空多余行（防止模板预填的样例数据残留）
            for col in ("B", "D", "E", "F", "G", "H", "I", "J", "K", "L"):
                write_to_cell(sheet, f"{col}{row_num}", "")

    # 3. Total 行（Total 行号 = photo_start + max_rows）
    total_row = photo_start + max_rows  # 5行模板=10, 10行模板=15
    write_to_cell(sheet, f"F{total_row}", int(total_qty) if total_qty == int(total_qty) else total_qty)
    write_to_cell(sheet, f"I{total_row}", round(total_amount, 2))
    write_to_cell(sheet, f"J{total_row}", round(total_gw, 2))
    write_to_cell(sheet, f"K{total_row}", round(total_vol, 3))

    # 4. 业务员/联系人信息（位置随 max_rows 变化）
    # 5行模板: D13, D14:E14, G14:H14, D15:L15, D16:L16
    # 10行模板: 整体下移 5 行 -> D18, D19:E19, G19:H19, D20:L20, D21:L21
    offset = max_rows - 5  # 5行=0, 10行=5
    served_by_row = 13 + offset
    contact_row = 14 + offset
    addr1_row = 15 + offset
    addr2_row = 16 + offset

    served_by = data.get("served_by", "Mr. Rick")
    if served_by:
        write_to_cell(sheet, f"D{served_by_row}", served_by)
    whatsapp = data.get("whatsapp", "")
    if whatsapp:
        write_to_cell(sheet, f"D{contact_row}", whatsapp)
    email = data.get("email", "")
    if email:
        write_to_cell(sheet, f"G{contact_row}", "  " + email)
    addr1 = data.get("address_line1", "")
    if addr1:
        write_to_cell(sheet, f"D{addr1_row}", addr1)
    addr2 = data.get("address_line2", "")
    if addr2:
        write_to_cell(sheet, f"D{addr2_row}", addr2)


def export_xlsx_to_pdf(xlsx_path: str, pdf_path: Optional[str] = None) -> Optional[str]:
    """
    把 xlsx 导出为 PDF。优先使用 Microsoft Excel，次选 WPS。
    成功返回 PDF 路径，失败返回 None。
    """
    if not os.path.isfile(xlsx_path):
        return None
    if not pdf_path:
        pdf_path = os.path.splitext(xlsx_path)[0] + ".pdf"
    abs_xlsx = os.path.abspath(xlsx_path)
    abs_pdf = os.path.abspath(pdf_path)

    # 尝试 Excel
    pdf_result = _export_with_excel(abs_xlsx, abs_pdf)
    if pdf_result:
        return pdf_result

    # 尝试 WPS
    pdf_result = _export_with_wps(abs_xlsx, abs_pdf)
    if pdf_result:
        return pdf_result

    return None


def _export_with_excel(xlsx_path: str, pdf_path: str) -> Optional[str]:
    try:
        import win32com.client as win32
        import pythoncom
    except ImportError:
        return None

    excel = None
    wb = None
    try:
        pythoncom.CoInitialize()
        excel = win32.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        wb = excel.Workbooks.Open(xlsx_path, ReadOnly=True)
        # 0 = xlTypePDF
        wb.ExportAsFixedFormat(0, pdf_path)
        return pdf_path if os.path.isfile(pdf_path) else None
    except Exception:
        return None
    finally:
        try:
            if wb is not None:
                wb.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            if excel is not None:
                excel.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _export_with_wps(xlsx_path: str, pdf_path: str) -> Optional[str]:
    try:
        import win32com.client as win32
        import pythoncom
    except ImportError:
        return None

    app = None
    wb = None
    try:
        pythoncom.CoInitialize()
        # WPS 表格 ProgID
        app = win32.DispatchEx("Ket.Application") if False else win32.DispatchEx("KWPS.Application")
        # 上面的逻辑容错——如果 KWPS.Application 不行也尝试 wps.Application
    except Exception:
        try:
            app = win32.DispatchEx("wps.Application")
        except Exception:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
            return None

    try:
        try:
            app.Visible = False
        except Exception:
            pass
        wb = app.Workbooks.Open(xlsx_path)
        # WPS 中导出 PDF 通常也是 ExportAsFixedFormat(0, ...)
        wb.ExportAsFixedFormat(0, pdf_path)
        return pdf_path if os.path.isfile(pdf_path) else None
    except Exception:
        return None
    finally:
        try:
            if wb is not None:
                wb.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            if app is not None:
                app.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def generate_quotation(template_path: str, output_xlsx: str, data: dict,
                       max_rows: int = 5, export_pdf: bool = False) -> Dict[str, Optional[str]]:
    """
    端到端生成报价单。
    返回 {"xlsx": path, "pdf": path or None, "error": str or None}
    """
    result = {"xlsx": None, "pdf": None, "error": None}
    if not os.path.isfile(template_path):
        result["error"] = f"模板不存在: {template_path}"
        return result

    try:
        wb = load_workbook(template_path)
        sheet = wb.active
        populate_quotation_template(sheet, data, max_rows=max_rows)
        os.makedirs(os.path.dirname(output_xlsx) or ".", exist_ok=True)
        wb.save(output_xlsx)
    except Exception as e:
        result["error"] = f"填充模板失败: {e}"
        return result

    # 修剪 WPS 残留图片引用
    try:
        _strip_wps_cellimages(output_xlsx)
    except Exception:
        pass

    result["xlsx"] = output_xlsx

    if export_pdf:
        pdf_path = export_xlsx_to_pdf(output_xlsx)
        result["pdf"] = pdf_path
        if not pdf_path:
            result["error"] = "PDF 导出失败（未检测到 Excel/WPS）。已保留 xlsx 文件。"

    return result
