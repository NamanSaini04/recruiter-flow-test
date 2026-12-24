"""Fictional released snapshots only; no real candidates or services."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shortlist import Release, _rows, export_xlsx
from test_shortlist_api import RELEASE


def test_excel_branding_preserves_literal_snapshot_values_and_freezes_header():
    data = deepcopy(RELEASE)
    data["note"] = '=HYPERLINK("https://example.test", "fictional")'
    snapshot = Release.model_validate(data)
    original = snapshot.model_dump(mode="json")
    sheet = load_workbook(BytesIO(export_xlsx(snapshot)), data_only=False).active

    assert sheet.freeze_panes == "A2"
    assert list(sheet.values) == [("Field", "Captured value"), *_rows(snapshot)]
    assert all(cell.data_type == "s" for row in sheet.iter_rows() for cell in row)
    for cell in sheet[1]:
        assert cell.fill.fill_type == "solid" and cell.fill.fgColor.rgb == "FF0E1428"
        assert cell.font.bold and cell.font.color.rgb == "FFF5EBD9"
        assert cell.border.bottom.style == "medium" and cell.border.bottom.color.rgb == "FFF96167"
    assert snapshot.model_dump(mode="json") == original
