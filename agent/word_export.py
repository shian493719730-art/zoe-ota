"""默认 Word 交付物：原生段落、表格、超链接和内嵌图片，不依赖其他格式的中间文件。"""
from __future__ import annotations
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse


def _inline(paragraph, text):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    pattern = r"\[([^\]]+)\]\((https?://[^\s)]+)\)|\*\*([^*]+)\*\*|`([^`]+)`"
    end = 0
    for m in re.finditer(pattern, str(text)):
        paragraph.add_run(str(text)[end:m.start()])
        if m.group(1):
            link = OxmlElement("w:hyperlink")
            link.set(qn("r:id"), paragraph.part.relate_to(m.group(2), RT.HYPERLINK, is_external=True))
            run = OxmlElement("w:r")
            value = OxmlElement("w:t"); value.text = m.group(1)
            run.append(value); link.append(run); paragraph._p.append(link)
        else:
            run = paragraph.add_run(m.group(3) or m.group(4))
            run.bold = bool(m.group(3))
        end = m.end()
    paragraph.add_run(str(text)[end:])


def _blocks(text: str):
    """把界面文本的标题、列表、表格转成原生 Word 元素；不写中间文件。"""
    lines = text.splitlines(); i = 0
    while i < len(lines):
        line = lines[i].strip(); i += 1
        if not line or re.fullmatch(r"[-*_]{3,}", line):
            continue
        if line.startswith("|"):
            rows = []
            while True:
                if not re.fullmatch(r"[|\s:\-]+", line):
                    rows.append([cell.strip() for cell in line.strip("|").split("|")])
                if i == len(lines) or not lines[i].strip().startswith("|"): break
                line = lines[i].strip(); i += 1
            if rows: yield {"table": rows}
        elif re.match(r"^#{1,6}\s", line):
            yield {"heading": line.lstrip("# "), "level": min(3, len(line) - len(line.lstrip("#")))}
        elif re.match(r"^[-*•]\s", line):
            yield {"text": line[2:], "bullet": True}
        else:
            yield {"text": line.lstrip("> ")}


def write_document(path: Path, title: str, content, images=None) -> Path:
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    path = Path(path)
    if path.suffix.lower() != ".docx":
        raise ValueError("文档默认保存为 Word (.docx)")
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Inches(1)
    for name in ("Normal", "Title", "Heading 1", "Heading 2", "Heading 3", "List Bullet"):
        style = doc.styles[name]; style.font.name = "Times New Roman"
        fonts = style.element.get_or_add_rPr().rFonts
        for theme in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn("w:" + theme), None)
        fonts.set(qn("w:eastAsia"), "PingFang SC" if sys.platform == "darwin" else "Microsoft YaHei")
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.space_after = Pt(6)
    for style_name in ("Title", "Heading 1", "Heading 2", "Heading 3"):
        for border in doc.styles[style_name].element.xpath("./w:pPr/w:pBdr/w:bottom"):
            border.set(qn("w:val"), "nil")
    doc.styles["Normal"].font.size = Pt(12)
    doc.styles["Normal"].paragraph_format.line_spacing = 1.1
    doc.styles["Title"].font.size = Pt(18)
    doc.styles["Heading 1"].font.size = Pt(15)
    for name in ("Title", "Heading 1", "Heading 2", "Heading 3"):
        doc.styles[name].paragraph_format.keep_with_next = True
    doc.add_heading(title, 0)
    blocks = list(_blocks(content)) if isinstance(content, str) else list(content)
    if images:
        blocks += [{"heading": "现场图片"}] + [{"image": str(p), "caption": Path(p).name} for p in images]
    for block in blocks:
        if "heading" in block:
            _inline(doc.add_heading(level=block.get("level", 1)), block["heading"])
        elif "table" in block:
            rows = block["table"]
            if not rows: continue
            width = max(map(len, rows)); table = doc.add_table(rows=0, cols=width)
            table.style = "Table Grid"
            borders = OxmlElement("w:tblBorders")
            for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
                item = OxmlElement("w:" + edge)
                for key, val in (("val", "single"), ("sz", "4"), ("color", "D9D9D9")):
                    item.set(qn("w:" + key), val)
                borders.append(item)
            table._tbl.tblPr.append(borders)
            for n, row in enumerate(rows):
                cells = table.add_row().cells
                for c, value in enumerate(row): _inline(cells[c].paragraphs[0], value)
                if n == 0:
                    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
                    for cell in cells:
                        for run in cell.paragraphs[0].runs: run.bold = True
            doc.add_paragraph()
        elif "image" in block:
            image = Path(block["image"])
            if not image.is_absolute(): image = path.parent / image
            if image.is_file():
                from PIL import Image
                with Image.open(image) as im:
                    w, h = im.size
                scale = min(6.3 / w, 7.8 / h)
                doc.add_picture(str(image), width=Inches(w * scale), height=Inches(h * scale))
                if block.get("caption"): doc.add_paragraph(block["caption"], style="Caption")
            else:
                doc.add_paragraph(f"图片文件未找到：{image.name}")
        else:
            _inline(doc.add_paragraph(style="List Bullet" if block.get("bullet") else "Normal"), block.get("text", ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def read_document(path: Path) -> str:
    from docx import Document
    doc = Document(path)
    return "\n".join([p.text for p in doc.paragraphs] + [" / ".join(c.text for c in row.cells) for t in doc.tables for row in t.rows])


def open_document(path: Path) -> dict:
    path = Path(path)
    if not path.is_file(): return {"ok": False, "message": "文件不存在，请重新生成报告"}
    if path.suffix.lower() in (".md", ".markdown"):
        # 不转换旧版文本；优先使用同一交付物已有的 Word 或 Excel。
        replacement = next((path.with_suffix(ext) for ext in (".docx", ".xlsx", ".pdf") if path.with_suffix(ext).is_file()), None)
        if replacement is None:
            return {"ok": False, "message": "旧版文件没有 Word 或 Excel 版本，请重新生成报告"}
        path = replacement
    try:
        if sys.platform == "darwin":
            result = subprocess.run(["open", str(path)], capture_output=True, timeout=10)
            if result.returncode != 0 and path.suffix.lower() == ".docx":
                result = subprocess.run(["open", "-a", "TextEdit", str(path)], capture_output=True, timeout=10)
            ok = result.returncode == 0
        elif sys.platform == "win32":
            os.startfile(str(path)); ok = True
        else:
            ok = subprocess.run(["xdg-open", str(path)], capture_output=True, timeout=10).returncode == 0
        return {"ok": ok, "path": str(path), "message": "已交给系统打开" if ok else "系统未能打开文件，请下载 Word 文件后使用文档软件打开"}
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "message": "打开文件失败，请下载后使用文档软件打开"}
