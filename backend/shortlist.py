"""Validated shortlist snapshots and bounded, offline export rendering."""
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import UUID
import json
import threading
import unicodedata

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator
from openpyxl import Workbook
from openpyxl.styles import Alignment
from reportlab import __file__ as reportlab_file
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4

from candidate_assessment import calculate_framework_score
from candidate_assessment_result import CandidateAssessmentResult, validate_assessment_for_framework
from competency_framework import CompetencyFramework

MAX_EXPORT_BYTES = 5 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
MAX_PDF_CHARACTERS = 200000
MAX_PDF_PAGES = 250
PDF_FONT = "ShortlistVera"
_PDF_RENDER_LOCK = threading.Lock()


def valid_note(value: str) -> str:
    if any(unicodedata.category(ch) in ("Cc", "Cf") and ch not in "\n\t" for ch in value):
        raise ValueError("Notes contain unsupported control characters.")
    return value


class ShortlistInputItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["apply", "hunt"]
    id: UUID
    note: str = Field(strict=True, max_length=1000)
    _note = field_validator("note")(valid_note)


class ShortlistSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)
    note: str = Field(strict=True, max_length=2000)
    items: list[ShortlistInputItem] = Field(max_length=25)
    _note = field_validator("note")(valid_note)

    @model_validator(mode="after")
    def validate_unique(self):
        if len({(item.kind, item.id) for item in self.items}) != len(self.items):
            raise ValueError("A candidate can be selected only once per source.")
        return self


class ShortlistReleaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)
    request_id: UUID


class DraftItem(ShortlistInputItem):
    label: str = Field(strict=True, min_length=1, max_length=1000)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=0, le=2147483647)
    note: str = Field(strict=True, max_length=2000)
    items: list[DraftItem] = Field(max_length=25)
    _note = field_validator("note")(valid_note)

    @model_validator(mode="after")
    def validate_unique(self):
        if len({(item.kind, item.id) for item in self.items}) != len(self.items):
            raise ValueError("Duplicate candidate.")
        return self


class Override(BaseModel):
    model_config = ConfigDict(extra="forbid")
    competency_name: str = Field(strict=True, min_length=1, max_length=120)
    score: int = Field(strict=True, ge=0, le=100)
    event_id: int = Field(strict=True, ge=1, le=9007199254740991)


class SnapshotAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    competency_revision: int = Field(strict=True, ge=0, le=2147483647)
    # Older releases did not capture model provenance; do not invent it or
    # change their JSON field shape when validating and returning snapshots.
    model_id: str | None = Field(default=None, strict=True, min_length=1, max_length=120)
    framework: CompetencyFramework
    assessment_result: CandidateAssessmentResult
    overall_score: float | None = Field(strict=True, ge=0, le=100, allow_inf_nan=False)
    coverage: float = Field(strict=True, ge=0, le=100, allow_inf_nan=False)
    overrides: list[Override] = Field(max_length=10)
    adjusted_overall_score: float | None = Field(strict=True, ge=0, le=100, allow_inf_nan=False)
    adjusted_coverage: float = Field(strict=True, ge=0, le=100, allow_inf_nan=False)

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        data = handler(self)
        if "model_id" not in self.model_fields_set:
            data.pop("model_id", None)
        return data

    def validate_for_kind(self, kind):
        sources = frozenset(("cv", "screening")) if kind == "apply" else frozenset(("recruiter_submitted_unverified",))
        validate_assessment_for_framework(self.assessment_result, self.framework, allowed_sources=sources)
        scores = {item.competency_name: item.score for item in self.assessment_result.competencies}
        original = calculate_framework_score(self.framework, scores)
        names = [item.competency_name for item in self.overrides]
        if len(set(names)) != len(names) or any(name not in scores for name in names):
            raise ValueError("Invalid shortlist overrides.")
        for item in self.overrides:
            scores[item.competency_name] = item.score
        adjusted = calculate_framework_score(self.framework, scores)
        if (self.overall_score != original["score"] or self.coverage != original["coverage"] or
            self.adjusted_overall_score != adjusted["score"] or self.adjusted_coverage != adjusted["coverage"]):
            raise ValueError("Invalid shortlist scoring.")


class ReleaseItem(DraftItem):
    assessment: SnapshotAssessment | None

    @model_validator(mode="after")
    def check_assessment(self):
        if self.assessment:
            self.assessment.validate_for_kind(self.kind)
        return self


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: UUID
    job_id: UUID
    version: int = Field(strict=True, ge=1, le=2147483647)
    release_id: UUID
    released_at: AwareDatetime
    released_by: UUID
    draft_revision: int = Field(strict=True, ge=1, le=2147483647)
    note: str = Field(strict=True, max_length=2000)
    items: list[ReleaseItem] = Field(min_length=1, max_length=25)
    _note = field_validator("note")(valid_note)

    @model_validator(mode="after")
    def validate_unique(self):
        if len({(item.kind, item.id) for item in self.items}) != len(self.items):
            raise ValueError("Duplicate candidate.")
        if len(json.dumps(self.model_dump(mode="json"), ensure_ascii=False).encode("utf-8")) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Snapshot exceeds export limit.")
        return self


class ExportError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def _value(value):
    return "Not available" if value is None else str(value)


def _rows(release: Release):
    """Only materialize captured snapshot values, preserving missing scores."""
    rows = [("Release version", str(release.version)), ("Release ID", str(release.release_id)),
            ("Requisition ID", str(release.job_id)), ("Client ID", str(release.client_id)),
            ("Released at", release.released_at.isoformat()), ("Released by", str(release.released_by)),
            ("Draft revision", str(release.draft_revision)), ("Shortlist note", release.note)]
    for item in release.items:
        rows.extend([("Candidate source", "APPLY" if item.kind == "apply" else "HUNT (title unverified)"),
                     ("Candidate ID", str(item.id)), ("Candidate label", item.label), ("Candidate note", item.note)])
        assessment = item.assessment
        if assessment is None:
            rows.append(("Assessment", "No saved assessment. Scores and evidence unavailable."))
            continue
        rows.extend([("Assessment ID", str(assessment.assessment_id)),
                     ("Assessment model", assessment.model_id if assessment.model_id is not None else "Not recorded in this release"),
                     ("Assessment provenance", "FICTIONAL MOCK - NOT A REAL AI ASSESSMENT" if assessment.model_id == "fictional-mock-only" else "Review source and evidence"),
                     ("Captured framework revision", str(assessment.competency_revision)),
                     ("Original AI overall score", _value(assessment.overall_score)),
                     ("Original AI coverage", str(assessment.coverage)),
                     ("Recruiter-adjusted overall score", _value(assessment.adjusted_overall_score)),
                     ("Recruiter-adjusted coverage", str(assessment.adjusted_coverage))])
        overrides = {entry.competency_name: entry for entry in assessment.overrides}
        entries = {entry.competency_name: entry for entry in assessment.assessment_result.competencies}
        for competency in assessment.framework.competencies:
            result = entries[competency.name]
            override = overrides.get(competency.name)
            rows.extend([("Competency", competency.name), ("Definition", competency.description),
                         ("Captured weight", str(competency.weight)), ("Original AI score", _value(result.score)),
                         ("Recruiter-adjusted score", _value(override.score if override else result.score)),
                         ("Manual override event", str(override.event_id) if override else "None"),
                         ("AI rationale", result.rationale)])
            if not result.evidence:
                rows.append(("Evidence", "None supplied"))
            for evidence in result.evidence:
                source = {"cv": "Submitted CV", "screening": f"Screening answer {evidence.question_id}",
                          "recruiter_submitted_unverified": "Recruiter-submitted evidence (unverified)"}[evidence.source]
                rows.extend([("Evidence source", source), ("Evidence quote", evidence.quote)])
            if not result.missing_evidence:
                rows.append(("Missing information", "None reported"))
            for missing in result.missing_evidence:
                rows.append(("Missing information", missing))
    return rows


def _finish_export(data: bytes):
    if len(data) > MAX_EXPORT_BYTES:
        raise ExportError("Released snapshot is too large to export.", 413)
    return data


def export_xlsx(release: Release) -> bytes:
    output = BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Released shortlist"
    for row in [("Field", "Captured value"), *_rows(release)]:
        cells = []
        for value in row:
            # Explicit strings avoid formula interpretation for every value,
            # including whitespace or control prefixes. Never truncate cells.
            if len(value) > 32767 or any(ord(ch) < 32 and ch not in "\t\n\r" for ch in value):
                raise ExportError("Released snapshot contains text unsupported by Excel.")
            cells.append(value)
        sheet.append(cells)
        for cell in sheet[sheet.max_row]:
            cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.column_dimensions["A"].width = 34
    sheet.column_dimensions["B"].width = 90
    try:
        workbook.save(output)
    except (ValueError, TypeError) as exc:
        raise ExportError("Released snapshot contains text unsupported by Excel.") from exc
    return _finish_export(output.getvalue())


def export_pdf(release: Release) -> bytes:
    # ReportLab dynamically subsets globally registered fonts. Serialize
    # rendering so concurrent requests cannot cross-contaminate font state.
    with _PDF_RENDER_LOCK:
        return _export_pdf_locked(release)


def _export_pdf_locked(release: Release) -> bytes:
    rows = _rows(release)
    text = "\n".join(f"{key}: {value}" for key, value in rows)
    if len(text) > MAX_PDF_CHARACTERS:
        raise ExportError("Released snapshot is too large for PDF export.", 413)
    try:
        if PDF_FONT not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(PDF_FONT, str(Path(reportlab_file).parent / "fonts" / "Vera.ttf")))
        font = pdfmetrics.getFont(PDF_FONT)
        if any((ord(ch) not in font.face.charWidths) for ch in text if ch != "\n"):
            raise ExportError("Released snapshot contains characters unsupported by PDF export.")
        output = BytesIO()
        pdf = canvas.Canvas(output, pagesize=A4, pageCompression=1)
        width, height = A4
        margin, line_height, y, pages = 40, 13, height - 40, 1
        pdf.setFont(PDF_FONT, 9)
        for logical_line in text.split("\n"):
            line = logical_line
            while line:
                if y < margin:
                    pages += 1
                    if pages > MAX_PDF_PAGES:
                        raise ExportError("Released snapshot is too large for PDF export.", 413)
                    pdf.showPage(); pdf.setFont(PDF_FONT, 9); y = height - margin
                low, high = 1, min(len(line), 512)
                while low < high:
                    mid = (low + high + 1) // 2
                    if pdfmetrics.stringWidth(line[:mid], PDF_FONT, 9) <= width - 2 * margin:
                        low = mid
                    else:
                        high = mid - 1
                pdf.drawString(margin, y, line[:low]); line = line[low:]; y -= line_height
            if not logical_line:
                y -= line_height
        pdf.save()
        return _finish_export(output.getvalue())
    except ExportError:
        raise
    except (ValueError, TypeError, OSError) as exc:
        raise ExportError("Released snapshot could not be rendered as PDF.") from exc
