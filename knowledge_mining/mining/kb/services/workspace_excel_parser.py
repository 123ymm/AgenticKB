"""Excel 输入表的纯解析器；在可取消的子进程中调用，不访问数据库或执行公式。

预览和确认使用同一解析函数及全量类型推断，避免样本是数字、后半段却是文本。
输入大小、解压量、工作表数及实际访问单元格数均有上限。
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from datetime import date, datetime, time
from xml.etree import ElementTree

from openpyxl import load_workbook

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_ROWS = 10_000
MAX_COLUMNS = 200
MAX_CELLS = 500_000
MAX_SHEETS = 50
MAX_CELL_CHARS = 32_767
SAMPLE_ROWS = 50


class ExcelInputError(ValueError):
    """可向用户展示的文件或选择错误；异常仅携带稳定错误码。"""


def _bounds(rows, columns):
    if rows > MAX_ROWS + 1 or columns > MAX_COLUMNS or rows * columns > MAX_CELLS:
        raise ExcelInputError("excel_sheet_limits_exceeded")


def _archive_guard(content):
    # 与现有制品向导一致，拒绝高压缩比和过大 ZIP；额外收紧工作区同步预算。
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = archive.infolist()
        expanded = sum(m.file_size for m in members)
        compressed = sum(max(m.compress_size, 1) for m in members)
        if len(members) > 1000 or expanded > MAX_EXPANDED_BYTES or expanded > compressed * 100:
            raise ExcelInputError("xlsx_archive_limits_exceeded")
        # openpyxl 默认 XML 解析器不应接收 DTD/实体声明。
        for member in members:
            if member.filename.endswith(".xml"):
                with archive.open(member) as stream:
                    tail = b""
                    while chunk := stream.read(65536):
                        scan = (tail + chunk).upper()
                        if b"<!DOCTYPE" in scan or b"<!ENTITY" in scan:
                            raise ExcelInputError("invalid_excel")
                        tail = scan[-16:]


def _value(value, number_format=""):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat(), "date" if not isinstance(value, time) else "text"
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        return value, "bool"
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return None, None
        # 仅解释无歧义的 000000 格式；其他自定义格式保留底层值并在界面说明。
        if re.fullmatch(r"0{2,100}", number_format) and value >= 0 and int(value) == value:
            return str(int(value)).zfill(len(number_format)), "text"
        return value, "number"
    text = str(value)
    if len(text) > MAX_CELL_CHARS:
        raise ExcelInputError("excel_cell_too_large")
    return text, "text"


def _headers(values):
    used, names = set(), []
    for index, value in enumerate(values, 1):
        base = str(value).strip() if value is not None and str(value).strip() else f"列{index}"
        name, suffix = base, 2
        while name in used:
            name = f"{base}_{suffix}"
            suffix += 1
        used.add(name)
        names.append(name)
    return names


def _table(raw_rows, header_row, warnings):
    if header_row < 1 or header_row > len(raw_rows):
        raise ExcelInputError("invalid_header_row")
    width = max((len(row) for row in raw_rows[header_row - 1:]), default=0)
    if not width:
        raise ExcelInputError("empty_sheet")
    header = raw_rows[header_row - 1]
    names = _headers([header[i][0] if i < len(header) else None for i in range(width)])
    columns = [{"column_id": f"c{i+1}", "name": name, "type": "text"} for i, name in enumerate(names)]
    rows, kinds = [], [set() for _ in columns]
    for original_row, values in enumerate(raw_rows[header_row:], header_row + 1):
        if all(v is None or (isinstance(v, str) and not v.strip()) for v, _ in values):
            continue
        data = {}
        for i, col in enumerate(columns):
            value, kind = values[i] if i < len(values) else (None, None)
            data[col["column_id"]] = value
            if kind:
                kinds[i].add(kind)
        rows.append({"source_row": original_row, "data": data})
    for i, column in enumerate(columns):
        column["type"] = next(iter(kinds[i])) if len(kinds[i]) == 1 else "text"
        if column["type"] == "text":
            for row in rows:
                value = row["data"][column["column_id"]]
                if value is not None and not isinstance(value, str):
                    row["data"][column["column_id"]] = str(value)
    return {"columns": columns, "rows": rows, "row_count": len(rows), "warnings": sorted(warnings)}


def parse_excel(content: bytes, file_name: str, sheet: str | None = None, header_row: int = 1):
    """无 sheet 时只返回目录；指定 sheet 时解析该表，保留 Excel 原行号。

    xlsx 读取缓存公式值，无缓存时置空并提示；xls 由 xlrd 读取缓存值。
    合并单元格只保留左上角，不向下填充。
    """
    if len(content) > MAX_UPLOAD_BYTES:
        raise ExcelInputError("file_too_large")
    suffix = file_name.rsplit(".", 1)[-1].lower()
    if suffix not in {"xlsx", "xls"}:
        raise ExcelInputError("unsupported_file_type")
    try:
        if suffix == "xlsx":
            _archive_guard(content)
            return _xlsx(content, sheet, header_row)
        return _xls(content, sheet, header_row)
    except ExcelInputError:
        raise
    except Exception as exc:
        raise ExcelInputError("invalid_excel") from exc


def _xlsx(content, sheet, header_row):
    warnings = set()
    book = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
    formulas = None
    try:
        if len(book.sheetnames) > MAX_SHEETS:
            raise ExcelInputError("too_many_sheets")
        if sheet is None:
            return {"sheets": book.sheetnames}
        if sheet not in book.sheetnames:
            raise ExcelInputError("unknown_sheet")
        selected = book[sheet]
        _bounds(selected.max_row or 0, selected.max_column or 0)
        # 忽略不可靠的 dimension 元数据，循环中按实际行数与宽度再次限额。
        selected.reset_dimensions()
        formulas = load_workbook(io.BytesIO(content), read_only=True, data_only=False, keep_links=False)
        formula_sheet = formulas[sheet]
        formula_sheet.reset_dimensions()
        raw, cells = [], 0
        for row_number, (values, formula_row) in enumerate(zip(selected.rows, formula_sheet.rows), 1):
            _bounds(row_number, len(values))
            cells += len(values)
            if cells > MAX_CELLS:
                raise ExcelInputError("excel_sheet_limits_exceeded")
            row = []
            for cell, formula_cell in zip(values, formula_row):
                if formula_cell.data_type == "f":
                    warnings.add("formula_cached_values")
                    if cell.value is None:
                        warnings.add("formula_cache_missing")
                if cell.data_type == "e":
                    warnings.add("excel_error_cells")
                    row.append((None, None))
                else:
                    row.append(_value(cell.value, cell.number_format or ""))
            raw.append(row)
        # 只需判断是否有合并区域；限制过的 XML 使用流式扫描，避免整树展开。
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            with archive.open(selected._worksheet_path) as stream:
                for _, element in ElementTree.iterparse(stream, events=("end",)):
                    if element.tag.endswith("}mergeCell"):
                        warnings.add("merged_cells_not_filled")
                    element.clear()
        return _table(raw, header_row, warnings)
    finally:
        book.close()
        if formulas:
            formulas.close()


def _xls(content, sheet, header_row):
    # xlrd 只服务旧版 .xls；延迟导入使仅部署 xlsx 能力的环境仍可正常使用。
    try:
        import xlrd
    except ImportError as exc:  # pragma: no cover - 生产依赖缺失保护
        raise ExcelInputError("xls_support_unavailable") from exc

    book = xlrd.open_workbook(file_contents=content, on_demand=True, formatting_info=True)
    try:
        names = book.sheet_names()
        if len(names) > MAX_SHEETS:
            raise ExcelInputError("too_many_sheets")
        if sheet is None:
            return {"sheets": names}
        if sheet not in names:
            raise ExcelInputError("unknown_sheet")
        selected = book.sheet_by_name(sheet)
        _bounds(selected.nrows, selected.ncols)
        warnings = {"xls_cached_values"}
        if selected.merged_cells:
            warnings.add("merged_cells_not_filled")
        raw = []
        for row in selected.get_rows():
            values = []
            for cell in row:
                if cell.ctype == xlrd.XL_CELL_ERROR:
                    warnings.add("excel_error_cells")
                    values.append((None, None))
                    continue
                value = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    value = xlrd.xldate_as_datetime(value, book.datemode)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(value)
                fmt = book.format_map.get(book.xf_list[cell.xf_index].format_key)
                values.append(_value(value, fmt.format_str if fmt else ""))
            raw.append(values)
        return _table(raw, header_row, warnings)
    finally:
        book.release_resources()
