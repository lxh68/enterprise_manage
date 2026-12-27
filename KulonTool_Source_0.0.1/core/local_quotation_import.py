"""Read KULON quotation DOCX/text PDF into a PI draft. No GUI, network or writes."""
from decimal import Decimal, InvalidOperation
import hashlib
import io
from pathlib import Path
import re
import unicodedata
import zipfile


def text(value):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(value or ''))).strip()


def key(value):
    return re.sub(r'[^a-z0-9]', '', text(value).lower())


def number(value, *, quantity=False):
    raw = text(value)
    raw = re.sub(r'^(?:USD|EUR|GBP|RMB|CNY|HKD|AUD|CAD|SGD|JPY|HK\$|US\$|A\$|C\$|S\$|[$€£¥￥])\s*', '', raw, flags=re.I)
    raw = re.sub(r'\s*(?:PCS?|pieces?)$', '', raw, flags=re.I)
    if ',' in raw and not re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?',raw):
        raise ValueError('数量或单价的小数/分组符号不明确，请核对原报价')
    raw=raw.replace(',','')
    if not re.fullmatch(r'\d+(?:\.\d+)?', raw):
        raise ValueError('数量或单价无法可靠识别，请使用原始DOCX或核对报价表格')
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError('报价数量或单价格式错误') from None
    if value > Decimal('1000000000') or (quantity and value <= 0):
        raise ValueError('报价数量或单价超出范围')
    return format(value, 'f')


def headers(row):
    result = {}
    for i, cell in enumerate(row):
        value = key(cell)
        for field, candidates in [('model',('model',)),('qty',('qty','quantity')),('price',('unitprice',))]:
            if field not in result and any(v in value for v in candidates):
                result[field] = i
    return result if len(result) == 3 else None


def products_from_table(rows):
    for start, row in enumerate(rows):
        mapping = headers(row)
        if mapping is None and start+1 < len(rows):
            next_row = rows[start+1]
            if len(row) == len(next_row):
                mapping = headers([str(a or '')+' '+str(b or '') for a,b in zip(row,next_row)])
                if mapping:
                    start += 1
        if mapping is None:
            continue
        products=[]
        for cells in rows[start+1:]:
            joined=text(' '.join(str(c or '') for c in cells))
            if not joined or headers(cells):
                continue
            if re.search(r'\b(?:Total Payment|Total Amount|Shipping Costs|CO\s*&\s*B/?L Fee)\b',joined,re.I):
                break
            if max(mapping.values()) >= len(cells):
                raise ValueError('报价商品表列数异常')
            model=text(cells[mapping['model']])
            # Detailed KULON quotations use paired KGS/CBM rows per product.
            if re.search(r'\bCBM\b',joined,re.I) and not re.search(r'\bKGS?\b',joined,re.I):
                if not model or (products and model == products[-1]['model']):
                    continue
            if not model:
                if any(text(cells[mapping[f]]) for f in ('qty','price')):
                    raise ValueError('报价明细缺少型号，未导入不完整数据')
                continue
            products.append({'model':model,'qty':number(cells[mapping['qty']],quantity=True),
                             'unit_price':number(cells[mapping['price']]),'packing':''})
        if products:
            return products
    return []


def _unique_cells(row):
    seen=set(); result=[]
    for cell in row.cells:
        if cell._tc not in seen:
            seen.add(cell._tc); result.append(cell.text)
    return result


# ---------------------------------------------------------------------------
# Fees (freight / CO.&B/L / grand total)
#
# The quotation template prints these three rows right below the product table.
# ``products_from_table`` stops at the first of them, which used to drop the
# freight on import; the PI then totalled goods only.  Scan the same rows again
# for the amounts so the PI draft can carry them over.
# ---------------------------------------------------------------------------
_FEE_LABELS = (
    # "Total Payment for Goods" is the goods subtotal, NOT the payable total.
    # Only "Total Amount" (or a bare "Total Payment") includes freight.
    (r'Total\s*Amount|Grand\s*Total|Total\s*Payment(?!\s*for\s*Goods)',
     'total_amount_with_shipping'),
    (r'Shipping\s*Costs?|Freight\s*(?:Costs?|Charges?)?', 'shipping_costs'),
    (r'CO\s*[.&]\s*&?\s*B\s*/?\s*L\s*Fees?|CO\s*&\s*B/L', 'co_bl_fee'),
)

_ROW_NUMBER_RE = re.compile(r'\d[\d,]*(?:\.\d+)?')


def _amount_from_text(raw):
    """Return a two-decimal amount string, or None when the cell holds no number."""
    raw = text(raw)
    if not raw:
        return None
    match = _ROW_NUMBER_RE.search(raw)
    if not match:
        return None
    try:
        amount = Decimal(match.group(0).replace(',', ''))
    except InvalidOperation:
        return None
    if amount < 0 or amount > Decimal('1000000000'):
        return None
    return f'{amount:.2f}'


def _fees_from_text(line):
    """Split one flattened row on every fee label and read the amount after it.

    A single row often carries several labels (PDF extraction merges them):
    ``Total Payment USD 120.00 Shipping Costs USD 39.60``.  Taking the first
    number of the row would assign 120.00 to both, so each label only looks at
    its own slice.
    """
    found = {}
    hits = []
    for pattern, field in _FEE_LABELS:
        for match in re.finditer(pattern, line, re.I):
            hits.append((match.start(), match.end(), field))
    hits.sort()
    for position, (_, end, field) in enumerate(hits):
        stop = hits[position + 1][0] if position + 1 < len(hits) else len(line)
        value = _amount_from_text(line[end:stop])
        if value is not None and field not in found:
            found[field] = value
    return found


def fees_from_rows(rows):
    """Extract freight / CO.&B/L / grand total from a list of raw table rows."""
    found = {}
    for row in rows:
        for field, value in _fees_from_text(' '.join(text(c) for c in row)).items():
            found.setdefault(field, value)
    return found


def fees_from_lines(lines):
    """Fallback for PDFs whose totals sit outside the detected product table."""
    found = {}
    for line in lines:
        for field, value in _fees_from_text(line).items():
            found.setdefault(field, value)
    return found


# Labels that may share one flattened table row. Splitting on all of them keeps
# a value from swallowing the next label (e.g. "Attn: John E-mail: a@b.com").
_LABEL_SPLIT = (r'\s+(?:Quote\s*No\.?|Quote\s*Date|Purchaser|Address|Attn|'
                r'Tel(?:ephone)?|Phone|E-?mail|WhatsAPP|WhatsApp|Whatsap|Kulon\s*Attn)\s*[:：]')


def _clean_value(value):
    return re.split(_LABEL_SPLIT, text(value), flags=re.I)[0].strip()


def _field(lines, label):
    pattern = re.compile(r'^\s*(?:'+label+r')\s*[:：]\s*(.*)$',re.I)
    for i,line in enumerate(lines):
        match=pattern.match(line)
        if match:
            value=match.group(1).strip()
            if not value and i+1<len(lines): value=lines[i+1].strip()
            return _clean_value(value)
    return ''


# Only read contact fields from the CUSTOMER information table. The seller's
# business-card block also has "WhatsApp:" / "E-mail:" lines, and those must
# never overwrite buyer data.
_CUSTOMER_LABELS = (
    (r'Purchaser', 'company_name'),
    (r'Address', 'address_detail'),
    (r'Attn', 'attn'),
    (r'Tel(?:ephone)?|Phone', 'tel'),
    (r'E-?mail', 'email'),
    (r'WhatsAPP|WhatsApp|Whatsap', 'whatsapp'),
)


def _customer_table_fields(tables):
    result = {}
    for rows in tables:
        flat = [text(cell) for row in rows for cell in row]
        if not any(re.search(r'Purchaser', item, re.I) for item in flat):
            continue
        for row in rows:
            cells = [text(cell) for cell in row]
            for index, cell in enumerate(cells):
                for label, field in _CUSTOMER_LABELS:
                    match = re.match(r'^\s*'+label+r'\s*[:：]?\s*(.*)$', cell, re.I)
                    if not match:
                        continue
                    inline = _clean_value(match.group(1))
                    neighbour = _clean_value(cells[index+1]) if index+1 < len(cells) else ''
                    value = inline or neighbour
                    if value and not result.get(field):
                        result[field] = value
        break  # only the first customer information table
    return result


def import_local_quotation(filename):
    path=Path(filename)
    if path.suffix.lower() not in ('.docx','.pdf'):
        raise ValueError('请选择KULON报价单DOCX或可提取文字的PDF；不支持扫描件')
    if not path.is_file() or not 0<path.stat().st_size<=20*1024*1024:
        raise ValueError('报价文件不存在、为空或超过20MB')
    with path.open('rb') as stream:
        raw=stream.read(20*1024*1024+1)
    if len(raw)>20*1024*1024:
        raise ValueError('报价文件超过20MB')
    tables=[]; lines=[]
    if path.suffix.lower()=='.docx':
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if (sum(row.file_size for row in archive.infolist())>100*1024*1024
                    or len(archive.infolist())>5000 or 'word/document.xml' not in archive.namelist()):
                raise ValueError('DOCX结构或展开大小异常')
        from docx import Document
        document=Document(io.BytesIO(raw))
        lines.extend(p.text for p in document.paragraphs if p.text.strip())
        for table in document.tables:
            tables.append([[c.text for c in row.cells] for row in table.rows])
            for row in table.rows:
                lines.append(' '.join(text(c) for c in _unique_cells(row)))
    else:
        import fitz
        with fitz.open(stream=raw,filetype='pdf') as document:
            if document.needs_pass or not 0<len(document)<=50:
                raise ValueError('PDF已加密或超过50页，请使用原始DOCX')
            for page in document:
                lines.extend(page.get_text('text',sort=True).splitlines())
                detected=[]
                for strategy in ('lines','text'):
                    extracted=[table.extract() for table in page.find_tables(strategy=strategy).tables]
                    detected=[rows for rows in extracted if any(headers(row) for row in rows)]
                    if detected: break
                tables.extend(detected)
        if not any(line.strip() for line in lines):
            raise ValueError('此PDF没有可提取文字，暂不支持扫描件，请选择原始DOCX')
    lines=[unicodedata.normalize('NFKC',line).strip() for line in lines if line.strip()]
    quote_no=_field(lines,r'Quote\s*No\.?')
    if not quote_no:
        raise ValueError('未识别到KULON报价单号，请选择原始报价DOCX或清晰文字PDF')
    quote_no=quote_no.split()[0]
    products=[]
    for table in tables:
        products.extend(products_from_table(table))
    if not products:
        raise ValueError('未可靠识别商品表的型号、数量和单价，请选择原始DOCX；PDF不能仅凭外观导入')
    content='\n'.join(lines)
    codes=set(re.findall(r'\b(?:USD|EUR|GBP|RMB|CNY|HKD|AUD|CAD|SGD|JPY)\b',content))
    codes={'RMB' if code=='CNY' else code for code in codes}
    if len(codes)>1:
        raise ValueError('报价包含多个币种标记，请核对原文件后导入')
    symbols=set(re.findall(r'[€£]',content))
    if len(symbols)>1:
        raise ValueError('报价包含多个币种符号，请核对原文件')
    implied={'€':'EUR','£':'GBP'}.get(next(iter(symbols),''))
    if implied and codes and implied not in codes:
        raise ValueError('币种文字与金额符号不一致，请核对报价原件')
    currency=next(iter(codes),implied or 'USD')
    table_fields = _customer_table_fields(tables)
    client = {
        'company_name': _field(lines, 'Purchaser') or table_fields.get('company_name', ''),
        'attn': _field(lines, 'Attn') or table_fields.get('attn', ''),
        'address_detail': _field(lines, 'Address') or table_fields.get('address_detail', ''),
        # Contact fields are read only from the customer table, never from the
        # seller card block; blank means "leave the library value untouched".
        'tel': table_fields.get('tel', ''),
        'email': table_fields.get('email', ''),
        'whatsapp': table_fields.get('whatsapp', ''),
        'from_library': False,
    }
    fees = {}
    for table in tables:
        for field, value in fees_from_rows(table).items():
            fees.setdefault(field, value)
    for field, value in fees_from_lines(lines).items():
        fees.setdefault(field, value)
    shipping_costs = fees.get('shipping_costs', '')
    co_bl_fee = fees.get('co_bl_fee', '')
    total_amount = fees.get('total_amount_with_shipping', '')
    if not total_amount:
        # No printed grand total: derive one so the PI can still cross-check.
        goods = sum((Decimal(p['unit_price']) * Decimal(p['qty']) for p in products), Decimal(0))
        extras = sum((Decimal(value) for value in (shipping_costs, co_bl_fee) if value), Decimal(0))
        total_amount = f'{goods + extras:.2f}'
    return {'quote_no':quote_no,'client':client,
            'products':products,'currency_code':currency,
            'shipping_costs':shipping_costs,'co_bl_fee':co_bl_fee,
            'total_amount_with_shipping':total_amount,
            'local_source':{'filename':path.name,'quote_no':quote_no,'sha256':hashlib.sha256(raw).hexdigest()}}
