"""Editor only. Infer structure from bounded in-memory material. Never import rows or follow links."""
import base64
import csv
import io
import posixpath
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET

from .source_docs import sensitive
from .workbench_plan import checked_template


def _xml(book, member):
    part = book.getinfo(member)
    if part.file_size > 6 * 1024 * 1024 or part.flag_bits & 1:
        raise ValueError("文档分段过大或已加密，请另存小样本。")
    body = book.read(part)
    if b"\0" in body or re.search(br"<!DOCTYPE|<!ENTITY",body,re.I):
        raise ValueError("不支持嵌入声明的文档。")
    return ET.fromstring(body)


def _text(node, limit=160):
    return "".join(t.text or "" for t in node.iterfind(".//{*}t"))[:limit].strip()


def _xlsx(book):
    names=book.namelist()
    path="xl/worksheets/sheet1.xml"
    if "xl/workbook.xml" in names:
        sheet=next((s for s in _xml(book,"xl/workbook.xml").iterfind(".//{*}sheet")
                    if s.get("state","visible")=="visible"),None)
        if sheet is None:
            raise ValueError("没有可见的工作表。")
        rel=next((v for k,v in sheet.attrib.items() if k.endswith("}id")),None)
        dest=next((r.get("Target","") for r in _xml(book,"xl/_rels/workbook.xml.rels")
                   if r.get("Id")==rel and r.get("TargetMode")!="External"),"")
        path=posixpath.normpath(posixpath.join("xl",dest)).lstrip("/")
        if not re.fullmatch(r"xl/worksheets/[\w.-]+\.xml",path):
            raise ValueError("找不到首张可见工作表。")
    table=_xml(book,path)
    hidden=set()
    for col in table.iterfind(".//{*}cols/{*}col"):
        if col.get("hidden") in ("1","true"):
            hidden.update(range(max(1,int(col.get("min","1"))),min(50,int(col.get("max","50")))+1))
    pool=[_text(s) for s in _xml(book,"xl/sharedStrings.xml").findall("{*}si")] if "xl/sharedStrings.xml" in names else []
    for row in table.iterfind(".//{*}sheetData/{*}row"):
        if row.get("hidden") in ("1","true"):
            continue
        cells=[]
        for cell in row.findall("{*}c"):
            ref=re.fullmatch(r"([A-Z]{1,3})[0-9]+",cell.get("r",""))
            index=0
            for char in ref[1] if ref else "":
                index=index*26+ord(char)-64
            if index>50 or len(cells)>=50:
                raise ValueError("请将首张工作表精简到 50 列以内。")
            cells.extend([""]*(index-1-len(cells)))
            val=cell.findtext("{*}v","")
            if cell.find("{*}f") is not None:
                val=""
            elif cell.get("t")=="s":
                val=pool[int(val)] if val.isdigit() else ""
            elif cell.get("t")=="inlineStr":
                val=_text(cell)
            cells.append(val)
        cells=[v for i,v in enumerate(cells,1) if i not in hidden]
        if any(cells):
            yield cells


def _document(book):
    doc=_xml(book,"word/document.xml")
    table=doc.find(".//{*}tbl")
    if table is not None:
        return ([_text(cell) for cell in row.findall("{*}tc")] for row in table.iterfind("{*}tr"))
    paragraphs=[]
    for p in doc.iterfind(".//{*}p"):
        s=_text(p,2500)
        if s:
            paragraphs.append([s])
            if len(paragraphs)>50:
                break
    return _outline(paragraphs)


def _outline(rows):
    for row in rows:
        text=row[0].strip()
        if re.match(r"^(?:字段|表头|列名)\s*[:：]",text):
            return [re.split(r"[,，、|；;\t]",re.split("[:：]",text,1)[1])]
    labels=[r[0].strip().lstrip("#-• ").split("：",1)[0] for r in rows if r[0].strip()]
    if not labels or any(len(s)>40 for s in labels):
        raise ValueError("文档中请提供一张表、每行一个字段，或写一行“字段：名称、类型、金额”。")
    return [labels]


def _type(label, values):
    if re.search("编号|代码|手机|证件|邮编|账号|电话|证券号",label):
        return "text"
    if re.search("日期|年月日",label) or values and all(re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}",s) for s in values):
        return "date"
    if label.startswith("是否") or values and all(s.lower() in ("true","false","是","否") for s in values):
        return "boolean"
    if values and all(re.fullmatch(r"[-+]?(?:0|[1-9]\d*)(?:\.\d+)?",s) for s in values):
        return "number"
    if not values and re.search("金额|数量|单价|价格|成本|收入|销量|费用|余额|估值|收益率|总价",label):
        return "number"
    return "text"


def inspect(data):
    if not isinstance(data,dict) or set(data)!={"format","content"}:
        raise ValueError("请直接提供文件内容，不接受路径或网址。")
    fmt,body=data["format"],data["content"]
    if fmt not in ("xlsx","csv","tsv","txt","md","docx") or not isinstance(body,str) or len(body)>5592408:
        raise ValueError("请选择 4 MB 以内的 XLSX、CSV、TSV、TXT、MD 或 DOCX。")
    try:
        payload=base64.b64decode(body,validate=True)
        if len(payload)>4194304:
            raise ValueError
        if fmt in ("docx","xlsx"):
            with zipfile.ZipFile(io.BytesIO(payload)) as book:
                if len(book.infolist())>512:
                    raise ValueError
                stream=_xlsx(book) if fmt=="xlsx" else _document(book)
                rows=[]
                for row in stream:
                    rows.append(row)
                    if len(rows)>50:
                        break
        else:
            try:
                text=payload.decode("utf-8-sig")
            except UnicodeDecodeError:
                text=payload.decode("gb18030")
            if "\0" in text:
                raise ValueError
            delimiter="\t" if fmt=="tsv" or "\t" in text[:1000] else ","
            stream=csv.reader(io.StringIO(text),delimiter=delimiter) if fmt in ("csv","tsv") else ([s] for s in text.splitlines())
            rows=[]
            for row in stream:
                if any(row):
                    rows.append(row)
                    if len(rows)>50:
                        break
    except (UnicodeError,RuntimeError,zlib.error,LookupError,zipfile.BadZipFile,ET.ParseError,csv.Error,ValueError,NotImplementedError,EOFError) as e:
        raise ValueError("未能读取文件。请确认格式、大小及表头，或另存为 CSV。") from e
    if fmt in ("txt","md") and rows:
        rows=_outline(rows)
    if not rows or not 1<=len(rows[0])<=50:
        raise ValueError("没有可用表头，请提供 1 到 50 个列名。")
    headers=[s.strip() for s in rows[0]]
    if len(set(headers))!=len(headers) or any(not h or len(h)>40 or h[0] in "=+@-" or sensitive(h) for h in headers):
        raise ValueError("请用不重复的纯文本列名，每项 1 至 40 字，移除公式和凭据。")
    fields=[]
    for i,label in enumerate(headers):
        values=[r[i].strip() for r in rows[1:] if len(r)>i and r[i].strip()]
        fields.append(dict(key="field_"+str(i+1),label=label,type=_type(label,values)))
    sheet=dict(label="导入台账",fields=fields)
    for f in fields:
        if f["type"]=="text":
            sheet.setdefault("search",f["key"])
            if re.search("类型|类别|地区|部门|分类|分组|状态",f["label"]):
                sheet.setdefault("filter",f["key"])
        elif f["type"]=="number":
            sheet.setdefault("total",f["key"])
    return checked_template(dict(format="canvasdesk.ledger",version=1,sheets=[sheet]))
