"""在目录中创建与资源管理器「新建」类似的空白文件（唯一命名、最小合法内容）。"""
from __future__ import annotations

import io
import os
import zipfile
from typing import List, Tuple

# (kind_id, 菜单显示名, 默认主文件名不含扩展名, 扩展名含点)
NEW_FILE_MENU_ITEMS: List[Tuple[str, str, str, str]] = [
    ("txt", "文本文档", "新建 文本文档", ".txt"),
    ("md", "Markdown", "新建 Markdown 文档", ".md"),
    ("rtf", "RTF 格式", "新建 RTF 文档", ".rtf"),
    ("json", "JSON", "新建 JSON 文档", ".json"),
    ("xml", "XML", "新建 XML 文档", ".xml"),
    ("html", "HTML", "新建 HTML 文档", ".html"),
    ("csv", "CSV", "新建 CSV 文档", ".csv"),
    ("py", "Python 源文件", "新建 Python 脚本", ".py"),
    ("js", "JavaScript", "新建 JavaScript 文件", ".js"),
    ("css", "CSS", "新建 CSS 文件", ".css"),
    ("yaml", "YAML", "新建 YAML 文档", ".yaml"),
    ("log", "日志", "新建 日志", ".log"),
    ("zip", "ZIP 压缩文件", "新建 压缩文件", ".zip"),
    ("bmp", "BMP 图像", "新建 BMP 图像", ".bmp"),
    ("docx", "Microsoft Word 文档", "新建 Microsoft Word 文档", ".docx"),
    ("xlsx", "Microsoft Excel 工作表", "新建 Microsoft Excel 工作表", ".xlsx"),
    ("pptx", "Microsoft PowerPoint 演示文稿", "新建 Microsoft PowerPoint 演示文稿", ".pptx"),
]


def unique_file_path(directory: str, stem: str, extension: str) -> str:
    """extension 含点，如 .txt；若已存在则追加 (2)、(3)…"""
    ext = extension if extension.startswith(".") else f".{extension}"
    base = os.path.join(directory, f"{stem}{ext}")
    if not os.path.exists(base):
        return base
    n = 2
    while True:
        candidate = os.path.join(directory, f"{stem} ({n}){ext}")
        if not os.path.exists(candidate):
            return candidate
        n += 1


def _write_text(path: str, text: str, encoding: str = "utf-8") -> None:
    with open(path, "w", encoding=encoding, newline="") as f:
        f.write(text)


def _minimal_rtf() -> str:
    return r"{\rtf1\ansi\deff0{\fonttbl{\f0\fswiss Arial;}}\f0\fs24\par}"


def _minimal_bmp_bytes() -> bytes:
    # 1x1 像素 24bpp BMP
    w, h = 1, 1
    row = (w * 3 + 3) // 4 * 4
    pixel = b"\xff\xff\xff" + b"\x00" * (row - 3)
    size = 14 + 40 + len(pixel)
    header = (
        b"BM"
        + size.to_bytes(4, "little")
        + b"\x00\x00\x00\x00"
        + (14 + 40).to_bytes(4, "little")
    )
    dib = (
        (40).to_bytes(4, "little")
        + w.to_bytes(4, "little", signed=True)
        + h.to_bytes(4, "little", signed=True)
        + (1).to_bytes(2, "little")
        + (24).to_bytes(2, "little")
        + (0).to_bytes(4, "little")
        + len(pixel).to_bytes(4, "little")
        + (0).to_bytes(4, "little")
        + (0).to_bytes(4, "little")
        + (0).to_bytes(4, "little")
        + (0).to_bytes(4, "little")
    )
    return header + dib + pixel


def _write_minimal_docx(path: str) -> None:
    ct = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    doc = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t></w:t></w:r></w:p></w:body>
</w:document>"""
    wrels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>
"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", wrels)


def _write_minimal_xlsx(path: str) -> None:
    ct = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
    wb = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""
    wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""
    sh = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>
"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sh)


def _write_minimal_pptx(path: str) -> None:
    ct = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>"""
    pres = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>
</p:presentation>"""
    pres_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
</Relationships>"""
    slide = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>
</p:sld>"""
    slide_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>
"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("ppt/presentation.xml", pres)
        z.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        z.writestr("ppt/slides/slide1.xml", slide)
        z.writestr("ppt/slides/_rels/slide1.xml.rels", slide_rels)


def create_blank_file(directory: str, kind_id: str) -> str:
    """在 directory 下创建唯一命名的空白文件，返回绝对路径。"""
    stem_map = {k: (s, ext) for k, _label, s, ext in NEW_FILE_MENU_ITEMS}
    if kind_id not in stem_map:
        raise ValueError(f"unknown kind: {kind_id}")
    stem, ext = stem_map[kind_id]
    path = unique_file_path(directory, stem, ext)
    os.makedirs(directory, exist_ok=True)

    if kind_id == "txt":
        _write_text(path, "")
    elif kind_id == "md":
        _write_text(path, "# \n\n")
    elif kind_id == "rtf":
        _write_text(path, _minimal_rtf(), encoding="utf-8")
    elif kind_id == "json":
        _write_text(path, "{}\n")
    elif kind_id == "xml":
        _write_text(path, '<?xml version="1.0" encoding="UTF-8"?>\n<root>\n</root>\n')
    elif kind_id == "html":
        _write_text(path, "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head><meta charset=\"utf-8\"/><title></title></head>\n<body>\n</body>\n</html>\n")
    elif kind_id == "csv":
        _write_text(path, "")
    elif kind_id == "py":
        _write_text(path, "# -*- coding: utf-8 -*-\n\n")
    elif kind_id == "js":
        _write_text(path, "// \n")
    elif kind_id == "css":
        _write_text(path, "/* */\n")
    elif kind_id == "yaml":
        _write_text(path, "# \n")
    elif kind_id == "log":
        _write_text(path, "")
    elif kind_id == "zip":
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("README.txt", "")
    elif kind_id == "bmp":
        with open(path, "wb") as f:
            f.write(_minimal_bmp_bytes())
    elif kind_id == "docx":
        _write_minimal_docx(path)
    elif kind_id == "xlsx":
        _write_minimal_xlsx(path)
    elif kind_id == "pptx":
        _write_minimal_pptx(path)
    else:
        raise ValueError(kind_id)
    return os.path.abspath(path)
