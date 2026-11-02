"""工作区 Excel 输入：解析护栏与 HTTP 接线契约。"""
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, UploadFile
from openpyxl import Workbook

from knowledge_mining.mining.kb.routes import workspaces as routes
from knowledge_mining.mining.kb.services.workspace_excel_parser import (
    ExcelInputError,
    parse_excel,
)
from knowledge_mining.mining.kb.services.workspace_service import WorkspaceError


def _xlsx() -> bytes:
    buffer = BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "产品"
    sheet.append(["型号", "功率", "功率"])
    sheet.append(["A100", 100, True])
    sheet.append(["A200", 200, False])
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def test_parser_lists_sheets_and_preserves_source_rows():
    content = _xlsx()
    assert parse_excel(content, "产品.xlsx") == {"sheets": ["产品"]}

    parsed = parse_excel(content, "产品.xlsx", "产品", 1)
    assert [column["name"] for column in parsed["columns"]] == ["型号", "功率", "功率_2"]
    assert [column["type"] for column in parsed["columns"]] == ["text", "number", "bool"]
    assert parsed["rows"][0] == {
        "source_row": 2,
        "data": {"c1": "A100", "c2": 100, "c3": True},
    }


def test_parser_rejects_non_excel():
    with pytest.raises(ExcelInputError, match="unsupported_file_type"):
        parse_excel(b"a,b\n1,2", "产品.csv")


@pytest.mark.asyncio
async def test_upload_route_forwards_file_and_returns_catalog():
    service = AsyncMock()
    service.upload.return_value = {
        "upload_id": "up-1", "file_name": "产品.xlsx",
        "sheets_json": ["产品"], "expires_at": "2026-11-02T10:00:00Z",
    }
    file = UploadFile(filename="产品.xlsx", file=BytesIO(_xlsx()))
    response = await routes.upload_excel("w", file, {"id": "u"}, service)
    assert response["sheets_json"] == ["产品"]
    args = service.upload.await_args.args
    assert args[0] == {"id": "u"}
    assert args[1:3] == ("w", "产品.xlsx")
    assert args[3].startswith(b"PK")


@pytest.mark.asyncio
async def test_confirm_route_forwards_idempotency_key():
    service = AsyncMock()
    service.confirm.return_value = {"table_id": "t-1", "title": "产品资料"}
    body = routes.ExcelConfirm(
        sheet="产品", header_row=1, title=" 产品资料 ",
        column_names=["型号", "功率"], idempotency_key="request-123",
    )
    response = await routes.confirm_excel("w", "up-1", body, {"id": "u"}, service)
    assert response["table_id"] == "t-1"
    service.confirm.assert_awaited_once_with(
        {"id": "u"}, "w", "up-1", "产品", 1, "产品资料",
        ["型号", "功率"], "request-123",
    )


def test_input_error_is_translated_to_stable_http_status():
    class InputError(WorkspaceError):
        code = "upload_expired"

    with pytest.raises(HTTPException) as caught:
        with routes._map_input_errors():
            raise InputError()
    assert caught.value.status_code == 410
    assert caught.value.detail == "upload_expired"
