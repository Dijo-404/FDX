"""Bounded, shared validation for both participant import API versions."""

from __future__ import annotations

import csv
import io
import zipfile
from itertools import islice
from xml.etree.ElementTree import ParseError

import xlrd
from fastapi import HTTPException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import EmailStr, TypeAdapter, ValidationError

MAX_IMPORT_ROWS = 50_000
MAX_IMPORT_BYTES = 10 * 1024**2
EMAIL = TypeAdapter(EmailStr)


def read_participant_rows(content: bytes, filename: str) -> list[dict]:
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Participant import exceeds the 10 MB maximum")
    suffix = filename.lower().rsplit(".", 1)[-1]
    try:
        if suffix == "csv":
            reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
            if reader.fieldnames and len(reader.fieldnames) > 100:
                raise HTTPException(status_code=413, detail="Participant files may contain at most 100 columns")
            rows = list(islice(reader, MAX_IMPORT_ROWS + 1))
        elif suffix in {"xlsx", "xlsm"}:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                members = archive.infolist()
                if len(members) > 1000 or sum(item.file_size for item in members) > 100 * 1024**2:
                    raise HTTPException(status_code=413, detail="Workbook expands beyond the import safety limit")
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                sheet = workbook.active
                if not sheet or (sheet.max_column and sheet.max_column > 100):
                    raise HTTPException(status_code=422, detail="A worksheet with at most 100 columns is required")
                values = iter(sheet.iter_rows(values_only=True))
                headers = [str(value or "").strip() for value in next(values, [])]
                rows = [dict(zip(headers, row)) for row in islice(values, MAX_IMPORT_ROWS + 1)]
            finally:
                workbook.close()
        elif suffix == "xls":
            workbook = xlrd.open_workbook(file_contents=content, on_demand=True)
            try:
                sheet = workbook.sheet_by_index(0)
                if sheet.ncols > 100 or sheet.nrows > MAX_IMPORT_ROWS + 1:
                    raise HTTPException(status_code=413, detail="Participant file exceeds the row or column limit")
                headers = [str(value or "").strip() for value in sheet.row_values(0)] if sheet.nrows else []
                rows = [dict(zip(headers, sheet.row_values(index))) for index in range(1, sheet.nrows)]
            finally:
                workbook.release_resources()
        else:
            raise HTTPException(status_code=422, detail="Participant file must be CSV, XLS, XLSX, or XLSM")
    except (
        UnicodeDecodeError,
        csv.Error,
        InvalidFileException,
        zipfile.BadZipFile,
        xlrd.XLRDError,
        ParseError,
        OSError,
        ValueError,
        KeyError,
        IndexError,
    ) as exc:
        raise HTTPException(status_code=422, detail="Participant file is invalid or could not be read") from exc
    if len(rows) > MAX_IMPORT_ROWS:
        raise HTTPException(status_code=413, detail=f"Participant files may contain at most {MAX_IMPORT_ROWS} rows")
    return rows


def participant_values(raw: dict) -> tuple[str, str, list[str]]:
    normalized = {str(key).strip().lower().replace("-", "").replace("_", ""): value for key, value in raw.items()}
    name = str(normalized.get("name") or "").strip()
    email = str(normalized.get("email") or normalized.get("emailid") or "").strip().lower()
    errors = []
    if not 1 <= len(name) <= 120:
        errors.append("name must contain between 1 and 120 characters")
    try:
        email = str(EMAIL.validate_python(email)).lower()
        if len(email) > 254:
            raise ValueError("email is too long")
    except (ValidationError, ValueError):
        errors.append("email is invalid")
    return name, email, errors
