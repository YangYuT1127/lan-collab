# -*- coding: utf-8 -*-
"""
无第三方依赖的 .xlsx / .docx / .csv 基础读写。
仅使用标准库：zipfile / xml.etree.ElementTree / csv / html。
说明：受标准库限制，仅保留基础文本与简单格式（加粗/斜体/标题层级），
公式、图片、复杂排版、合并单元格等不做保留。
"""
import csv
import io
import html
import zipfile
import xml.etree.ElementTree as ET

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


# --------------------------------------------------------------------------
# 通用辅助
# --------------------------------------------------------------------------
def esc(text):
    return html.escape(u"" if text is None else str(text), quote=False)


def col_letter(col):
    """0 -> A, 25 -> Z, 26 -> AA"""
    s = ""
    col += 1
    while col > 0:
        col, rem = divmod(col - 1, 26)
        s = chr(65 + rem) + s
    return s


def _parse_cell_ref(ref):
    """'B12' -> (row=11, col=1)"""
    col = 0
    i = 0
    while i < len(ref) and ref[i].isalpha():
        col = col * 26 + (ord(ref[i].upper()) - 64)
        i += 1
    row = int(ref[i:]) if ref[i:].isdigit() else 1
    return row - 1, col - 1


# --------------------------------------------------------------------------
# Excel (.xlsx) 导出
# --------------------------------------------------------------------------
def sheet_to_xlsx(cells, rows, cols):
    rows = int(rows or 20)
    cols = int(cols or 8)
    cell_lines = []
    for r in range(rows):
        row_cells = []
        for c in range(cols):
            val = cells.get("%d,%d" % (r, c))
            if val is None or val == "":
                continue
            ref = "%s%d" % (col_letter(c), r + 1)
            row_cells.append(
                '<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
                % (ref, esc(val))
            )
        if row_cells:
            cell_lines.append('<row r="%d">%s</row>' % (r + 1, "".join(row_cells)))

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>'
        % (NS_MAIN, "".join(cell_lines))
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="%s"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></sheets></workbook>'
        % NS_MAIN
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


# --------------------------------------------------------------------------
# Excel (.xlsx) 导入
# --------------------------------------------------------------------------
def _read_shared_strings(z):
    try:
        raw = z.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(raw)
    out = []
    for si in root.findall("{%s}si" % NS_MAIN):
        texts = [t.text or "" for t in si.iter("{%s}t" % NS_MAIN)]
        out.append("".join(texts))
    return out


def xlsx_to_sheet(data):
    cells = {}
    max_r, max_c = 0, 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        shared = _read_shared_strings(z)
        sheet_name = "xl/worksheets/sheet1.xml"
        for n in z.namelist():
            if n.startswith("xl/worksheets/") and n.endswith(".xml"):
                sheet_name = n
                break
        root = ET.fromstring(z.read(sheet_name))
        for c in root.iter("{%s}c" % NS_MAIN):
            ref = c.get("r", "A1")
            r, col = _parse_cell_ref(ref)
            t = c.get("t")
            val = ""
            if t == "inlineStr":
                is_el = c.find("{%s}is" % NS_MAIN)
                if is_el is not None:
                    val = "".join(x.text or "" for x in is_el.iter("{%s}t" % NS_MAIN))
            elif t == "s":
                v = c.find("{%s}v" % NS_MAIN)
                if v is not None and v.text is not None:
                    idx = int(v.text)
                    val = shared[idx] if 0 <= idx < len(shared) else ""
            else:
                v = c.find("{%s}v" % NS_MAIN)
                if v is not None:
                    val = v.text or ""
            if val != "":
                cells["%d,%d" % (r, col)] = val
                max_r = max(max_r, r)
                max_c = max(max_c, col)
    rows = max(20, max_r + 1)
    cols = max(8, max_c + 1)
    return {"cells": cells, "rows": rows, "cols": cols}


# --------------------------------------------------------------------------
# Word (.docx) 导出
# --------------------------------------------------------------------------
def _block_to_p(block):
    btype = block.get("type", "p")
    fmt = block.get("fmt", {}) or {}
    text = block.get("text", "")
    style = ""
    if btype == "h1":
        style = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
    elif btype == "h2":
        style = '<w:pPr><w:pStyle w:val="Heading2"/></w:pPr>'
    elif btype == "li":
        style = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
    rpr = ""
    if fmt.get("bold"):
        rpr += "<w:b/>"
    if fmt.get("italic"):
        rpr += "<w:i/>"
    rpr_xml = "<w:rPr>%s</w:rPr>" % rpr if rpr else ""
    return (
        "<w:p>%s<w:r>%s<w:t xml:space=\"preserve\">%s</w:t></w:r></w:p>"
        % (style, rpr_xml, esc(text))
    )


def blocks_to_docx(blocks):
    body = "".join(_block_to_p(b) for b in blocks)
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>'
        % (W_NS, body)
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>'
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="%s">'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>'
        '</w:styles>' % W_NS
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document_xml)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/styles.xml", styles)
    return buf.getvalue()


# --------------------------------------------------------------------------
# Word (.docx) 导入
# --------------------------------------------------------------------------
def docx_to_blocks(data):
    blocks = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    for p in root.iter("{%s}p" % W_NS):
        texts = [t.text or "" for t in p.iter("{%s}t" % W_NS)]
        text = "".join(texts)
        pstyle = p.find(".//{%s}pStyle" % W_NS)
        style_val = pstyle.get("{%s}val" % W_NS) if pstyle is not None else ""
        btype = "p"
        if style_val in ("Heading1", "heading 1"):
            btype = "h1"
        elif style_val in ("Heading2", "heading 2"):
            btype = "h2"
        if text.strip() == "" and not blocks:
            continue
        blocks.append({"type": btype, "text": text, "fmt": {}})
    if not blocks:
        blocks = [{"type": "p", "text": "", "fmt": {}}]
    return blocks


# --------------------------------------------------------------------------
# CSV 导入导出（表格）
# --------------------------------------------------------------------------
def sheet_to_csv(cells, rows, cols):
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in range(int(rows or 20)):
        row = []
        for c in range(int(cols or 8)):
            row.append(cells.get("%d,%d" % (r, c), ""))
        w.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


def csv_to_sheet(data):
    text = data.decode("utf-8-sig", errors="replace")
    reader = list(csv.reader(io.StringIO(text)))
    cells = {}
    max_r, max_c = 0, 0
    for r, row in enumerate(reader):
        for c, val in enumerate(row):
            if val != "":
                cells["%d,%d" % (r, c)] = val
                max_r = max(max_r, r)
                max_c = max(max_c, c)
    rows = max(20, max_r + 1)
    cols = max(8, max_c + 1)
    return {"cells": cells, "rows": rows, "cols": cols}
