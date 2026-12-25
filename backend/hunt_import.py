"""Bounded CSV/XLSX preview for recruiter-supplied, unverified HUNT profiles."""
import csv
import io
import zipfile
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath

from openpyxl import load_workbook
from hunt_search import normalize_profile_url, valid_source_title

MAX_FILE_BYTES = 256 * 1024
MAX_EXPANDED_BYTES = 2 * 1024 * 1024
MAX_ROWS = 50


class HuntImportError(ValueError):
    pass


def _xlsx_rows(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = [item.filename for item in entries]
            if not 1 <= len(entries) <= 100 or len(names) != len(set(names)):
                raise HuntImportError("Invalid workbook.")
            total = 0
            for item in entries:
                path = PurePosixPath(item.filename)
                if (path.is_absolute() or ".." in path.parts or "\\" in item.filename
                    or item.flag_bits & 1 or item.file_size > MAX_EXPANDED_BYTES
                    or item.filename.lower().startswith("xl/externallinks/")
                    or item.filename.lower().endswith(("vbaproject.bin", ".vba"))):
                    raise HuntImportError("Unsupported workbook.")
                total += item.file_size
                if total > MAX_EXPANDED_BYTES:
                    raise HuntImportError("Workbook is too large.")
                if item.filename.lower().endswith((".xml", ".rels")):
                    content = archive.read(item)
                    text = content.decode("utf-8-sig")
                    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
                        raise HuntImportError("Unsupported workbook.")
                    if item.filename.lower().endswith(".rels"):
                        root = ET.fromstring(text)
                        if any(element.attrib.get("TargetMode", "").casefold() == "external" for element in root.iter()):
                            raise HuntImportError("External workbook links are not supported.")
        workbook = load_workbook(io.BytesIO(data), read_only=False, data_only=False, keep_links=False)
        if len(workbook.worksheets) != 1 or len(workbook.sheetnames) != 1:
            raise HuntImportError("Workbook must have one visible sheet.")
        sheet = workbook.worksheets[0]
        if sheet.sheet_state != "visible" or sheet.max_row > MAX_ROWS + 1 or sheet.max_column > 2:
            raise HuntImportError("Workbook must have at most 50 rows and two columns.")
        if any(dim.hidden for dim in sheet.row_dimensions.values()) or any(dim.hidden for dim in sheet.column_dimensions.values()):
            raise HuntImportError("Hidden rows or columns are not supported.")
        rows = []
        for row in sheet.iter_rows():
            if any(cell.data_type == "f" or cell.hyperlink is not None for cell in row):
                raise HuntImportError("Formulas and hyperlinks are not supported.")
            rows.append([cell.value for cell in row])
        workbook.close()
        return rows
    except HuntImportError:
        raise
    except Exception as exc:
        raise HuntImportError("Invalid workbook.") from exc


def preview_hunt_import(data: bytes, kind: str):
    if not data or len(data) > MAX_FILE_BYTES:
        raise HuntImportError("File must be nonempty and at most 256 KiB.")
    if kind == "csv":
        try:
            text = data.decode("utf-8-sig")
            rows = []
            for row in csv.reader(io.StringIO(text, newline=""), strict=True):
                if len(rows) >= MAX_ROWS + 1:
                    raise HuntImportError("Use source_url,source_title headers and 1 to 50 rows.")
                rows.append(row)
        except (UnicodeDecodeError, csv.Error) as exc:
            raise HuntImportError("Invalid UTF-8 CSV.") from exc
    elif kind == "xlsx":
        rows = _xlsx_rows(data)
    else:
        raise HuntImportError("Use CSV or XLSX.")
    if not 2 <= len(rows) <= MAX_ROWS + 1 or rows[0] != ["source_url", "source_title"]:
        raise HuntImportError("Use source_url,source_title headers and 1 to 50 rows.")
    result, seen = [], set()
    for index, row in enumerate(rows[1:], start=2):
        if len(row) != 2 or any(not isinstance(value, str) for value in row):
            raise HuntImportError(f"Row {index}: both fields must be text.")
        source_url = normalize_profile_url(row[0].strip())
        title = row[1].strip()
        if not source_url or not valid_source_title(title) or title[0] in "=+-@":
            raise HuntImportError(f"Row {index}: invalid profile URL or title.")
        if source_url in seen:
            raise HuntImportError(f"Row {index}: duplicate profile URL in file.")
        seen.add(source_url)
        result.append({"source_url": source_url, "source_title": title})
    return result


def isolated_import_enabled(base, origin):
    """Independent local-only gate; never enables assessment generation."""
    import os
    from urllib.parse import urlsplit
    if (os.getenv("HUNT_IMPORT_ENABLED") != "true"
            or os.getenv("HUNT_IMPORT_ISOLATED_LOCAL_ONLY") != "true"
            or any(value for key, value in os.environ.items() if key.startswith(("RAILWAY_", "VERCEL_", "RENDER_"))
                   or key in ("RENDER", "VERCEL", "K_SERVICE", "DYNO", "AWS_LAMBDA_FUNCTION_NAME", "FLY_APP_NAME", "GAE_ENV", "FUNCTION_TARGET", "AZURE_FUNCTIONS_ENVIRONMENT"))
            or any(os.getenv(key) for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"))):
        return False
    try:
        server, browser = urlsplit(base), urlsplit(origin)
        return (server.scheme == "http" and server.hostname == "127.0.0.1" and server.port is not None
                and str(server.port) == os.getenv("HUNT_IMPORT_LOCAL_SUPABASE_PORT")
                and browser.scheme == "http" and browser.hostname in ("localhost", "127.0.0.1") and browser.port is not None
                and all(not (u.username or u.password or u.query or u.fragment or u.path not in ("", "/")) for u in (server, browser)))
    except ValueError:
        return False
