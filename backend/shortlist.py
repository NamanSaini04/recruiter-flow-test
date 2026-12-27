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
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab import __file__ as reportlab_file
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4

from candidate_assessment import calculate_framework_score
from candidate_assessment_result import CandidateAssessmentResult, validate_assessment_for_framework
from competency_framework import CompetencyFramework
from interviews import InterviewRecord
from shortlist_capture import CapturedPsychometric

MAX_EXPORT_BYTES = 5 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
MAX_PDF_CHARACTERS = 200000
MAX_PDF_PAGES = 250
PDF_FONT = "ShortlistVera"
PDF_BOLD_FONT = "ShortlistVeraBold"
PDF_BRAND_FONT = "ShortlistSpaceGroteskBold"
REPORT_LOGO = Path(__file__).resolve().parent / "assets" / "ai-by-ai.png"
REPORT_BRAND_FONT = Path(__file__).resolve().parent / "assets" / "space-grotesk-latin-700.ttf"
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
    # Older immutable releases contain only event ID and score. Their shape
    # stays unchanged rather than inventing an actor or rationale.
    reason: str | None = Field(default=None, strict=True, min_length=1, max_length=1000)
    actor_id: UUID | None = None
    created_at: AwareDatetime | None = None

    @model_validator(mode="before")
    @classmethod
    def complete_provenance(cls, value):
        if isinstance(value, dict):
            present = [key in value for key in ("reason", "actor_id", "created_at")]
            if any(present) and (not all(present) or any(value[key] is None for key in ("reason", "actor_id", "created_at"))):
                raise ValueError("Incomplete override provenance.")
        return value

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, value):
        if value is not None and not value.strip():
            raise ValueError("An override reason must be visible.")
        return valid_note(value) if value is not None else value

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        data = handler(self)
        for key in ("reason", "actor_id", "created_at"):
            if key not in self.model_fields_set:
                data.pop(key, None)
        return data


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
    interviews: list[InterviewRecord] | None = Field(default=None, max_length=25)
    psychometric: list[CapturedPsychometric] | None = Field(default=None, max_length=25)

    @model_validator(mode="before")
    @classmethod
    def captured_lists_are_not_null(cls, value):
        if isinstance(value, dict) and any(key in value and value[key] is None for key in ("interviews", "psychometric")):
            raise ValueError("Captured evidence must be a list.")
        return value

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        data = handler(self)
        for key in ("interviews", "psychometric"):
            if key not in self.model_fields_set:
                data.pop(key, None)
        return data

    @model_validator(mode="after")
    def check_assessment(self):
        if self.assessment:
            self.assessment.validate_for_kind(self.kind)
        for rows in [*(self.interviews or []), *(self.psychometric or [])]:
            if rows.candidate_kind != self.kind or rows.candidate_id != self.id:
                raise ValueError("Captured evidence does not belong to the candidate.")
        if len({x.id for x in self.interviews or []}) != len(self.interviews or []):
            raise ValueError("Duplicate captured interview.")
        if len({x.assignment_id for x in self.psychometric or []}) != len(self.psychometric or []):
            raise ValueError("Duplicate captured assessment.")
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
        for item in self.items:
            if any(record.created_by != self.released_by or record.updated_by != self.released_by
                   or record.framework_approved_by != self.released_by for record in item.interviews or []):
                raise ValueError("Invalid captured interview attribution.")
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
        rows.extend(_assessment_rows(item.assessment))
        rows.extend(_interview_rows(item.interviews))
        rows.extend(_psychometric_rows(item.psychometric))
    return rows



def _assessment_rows(assessment):
    rows = []
    if assessment is None:
        rows.append(("Assessment", "No saved AI assessment. AI scores and evidence unavailable."))
        return rows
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
                     ("Manual override reason", override.reason if override and override.reason is not None else "Not captured" if override else "None"),
                     ("Manual override actor", str(override.actor_id) if override and override.actor_id else "Not captured" if override else "None"),
                     ("Manual override recorded at", override.created_at.isoformat() if override and override.created_at else "Not captured" if override else "None"),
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


def _interview_rows(interviews):
    if interviews is None:
        return [("Interview records", "Not captured in this release.")]
    if not interviews:
        return [("Interview records", "No records captured.")]
    rows = [("Interview evaluation notice", "Human-entered ratings are not validated and are separate from AI scores; interviewer identity and evidence are not independently verified.")]
    for record in interviews:
        rows.extend([("Interview ID", str(record.id)), ("Interview version", str(record.revision)),
                     ("Interview status", record.status), ("Scheduled at", record.scheduled_at.isoformat()),
                     ("Duration minutes", str(record.duration_minutes)), ("Interviewer name (unverified)", record.interviewer_name),
                     ("Created by recruiter", str(record.created_by)), ("Created at", record.created_at.isoformat()),
                     ("Recorded by recruiter", str(record.updated_by)), ("Updated at", record.updated_at.isoformat()),
                     ("Interview framework revision", str(record.framework_revision)),
                     ("Framework approved by", str(record.framework_approved_by)), ("Framework approved at", record.framework_approved_at.isoformat()),
                     ("Interview notes", record.notes or "None recorded")])
        answers = {a.question_id: a.answer for a in record.answers}
        for competency in record.framework.competencies:
            rows.extend([("Interview competency", competency.name), ("Interview definition", competency.description),
                         ("Interview captured weight", str(competency.weight))])
            evaluation = next((e for e in record.evaluations if e.competency_name == competency.name), None)
            rows.extend([("Human interview rating", _value(evaluation.rating) if evaluation else "Not recorded"),
                         ("Interview evidence (unverified)", evaluation.evidence or "Not recorded" if evaluation else "Not recorded"),
                         ("Interview evaluation note", evaluation.note or "None recorded" if evaluation else "Not recorded")])
        for question in record.questions:
            rows.extend([("Interview question ID", str(question.id)), ("Interview question competency", question.competency_name), ("Interview question", question.question),
                         ("Recorded answer", answers.get(question.id, "Not recorded"))])
    return rows


def _psychometric_rows(assessments):
    if assessments is None:
        return [("Psychometric assessments", "Not captured in this release.")]
    if not assessments:
        return [("Psychometric assessments", "No current completed results captured; earlier response versions are not included.")]
    rows = [("Psychometric capture scope", "Only current completed assignments are captured; earlier response versions are not included.")]
    for assessment in assessments:
        result = assessment.result
        rows.extend([("Psychometric assignment", str(assessment.assignment_id)),
                     ("Psychometric template", str(assessment.template_id)),
                     ("Psychometric template version", str(assessment.template_version)),
                     ("Psychometric template kind", assessment.template_kind), ("Psychometric status", assessment.status),
                     ("Psychometric validation version", str(assessment.validation_version)),
                     ("Psychometric response version", str(assessment.response_version)),
                     ("Psychometric link revision", str(assessment.link_revision)),
                     ("Psychometric source kind", assessment.source_kind),
                     ("Psychometric source", result.source), ("Psychometric source version", assessment.source_version),
                     ("Psychometric layer", assessment.layer), ("Psychometric result schema", str(result.schema_version)),
                     ("Psychometric validity", result.validity),
                     ("Psychometric notice", "Indicative; discuss with candidate. Human decisions remain separate from all scores."),
                     ("Psychometric submitted at", assessment.submitted_at.isoformat())])
        if result.leadership:
            rows.extend([("Leadership raw score", str(result.leadership.raw_score)),
                         ("Leadership core index", str(result.leadership.core_index)),
                         ("Leadership comparison index", str(result.leadership.comparison_index)),
                         ("Leadership band", result.leadership.band)])
            for dimension in result.leadership.dimensions:
                rows.extend([("Leadership item ID", dimension.item_id),
                             ("Leadership dimension", f"{dimension.dimension}: {dimension.score}")])
        if result.saboteur:
            for pattern in result.saboteur.patterns:
                rows.append(("Saboteur self-rating", f"{pattern.pattern}: {pattern.rating} / 5 ({pattern.band})"))
            rows.extend([("Pattern summary", "No dominant pattern" if result.saboteur.no_dominant_pattern else
                          "Ties unresolved" if result.saboteur.ties_unresolved else ", ".join(result.saboteur.top_patterns)),
                         ("Pattern confidence", result.saboteur.confidence)])
    return rows


def _finish_export(data: bytes):
    if len(data) > MAX_EXPORT_BYTES:
        raise ExportError("Released snapshot is too large to export.", 413)
    return data


def _append_literal_excel_row(sheet, row):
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


def _style_excel_header(sheet):
    for cell in sheet[1]:
        cell.fill = PatternFill(fill_type="solid", fgColor="FF0E1428")
        cell.font = Font(bold=True, color="FFF5EBD9")
        cell.border = Border(bottom=Side(style="medium", color="FFF96167"))
    sheet.freeze_panes = "A2"


def _style_excel_page(sheet, *, wide=False):
    """Add print-friendly brand styling without changing captured values."""
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.sheet_properties.tabColor = "FF0E1428"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 2 if wide else 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = "1:1"
    sheet.oddFooter.center.text = "Prepared by Anam Irfan"
    sheet.oddFooter.right.text = "Page &P of &N"
    sheet.row_dimensions[1].height = 32
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if cell.row % 2 == 0:
                cell.fill = PatternFill(fill_type="solid", fgColor="FFF5EBD9")


def _comparison_rows(release: Release):
    """Present only saved scores; never map dissimilar captured frameworks."""
    items = release.items
    yield ("Captured comparison", *(f"Candidate {i}: {item.label}" for i, item in enumerate(items, 1)))
    yield ("Decision notice", *("Frameworks, evidence and coverage may differ; recruiter decides." for _ in items))
    yield ("Source", *("APPLY" if item.kind == "apply" else "HUNT (title unverified)" for item in items))
    yield ("Assessment model", *(item.assessment.model_id if item.assessment and item.assessment.model_id else "Not recorded" for item in items))
    yield ("Assessment provenance", *("FICTIONAL MOCK - NOT A REAL AI ASSESSMENT" if item.assessment and item.assessment.model_id == "fictional-mock-only" else "See captured model and evidence" if item.assessment else "Not available" for item in items))
    yield ("Framework revision", *(str(item.assessment.competency_revision) if item.assessment else "Not available" for item in items))
    yield ("Original AI overall score", *(_value(item.assessment.overall_score) if item.assessment else "Not available" for item in items))
    yield ("Original AI coverage (%)", *(_value(item.assessment.coverage) if item.assessment else "Not available" for item in items))
    yield ("Effective overall score", *(_value(item.assessment.adjusted_overall_score) if item.assessment else "Not available" for item in items))
    yield ("Effective coverage (%)", *(_value(item.assessment.adjusted_coverage) if item.assessment else "Not available" for item in items))

    assessments = [item.assessment for item in items if item.assessment is not None]
    def framework_key(assessment):
        return {c.name: (c.description, c.weight) for c in assessment.framework.competencies}
    if len(assessments) < 2 or any(framework_key(value) != framework_key(assessments[0]) for value in assessments[1:]):
        yield ("Competency comparison", "Unavailable: at least two matching captured frameworks are required.", *("" for _ in items[1:]))
        return
    yield ("Competency comparison", *("Captured definitions and weights match; evidence and models may differ." for _ in items))
    for competency in assessments[0].framework.competencies:
        label = f"{competency.name} | {competency.description} | weight {competency.weight}%"
        for effective in (False, True):
            cells = []
            for item in items:
                assessment = item.assessment
                if assessment is None:
                    cells.append("Not available")
                    continue
                result = next(c for c in assessment.assessment_result.competencies if c.competency_name == competency.name)
                override = next((o for o in assessment.overrides if o.competency_name == competency.name), None)
                value = override.score if effective and override else result.score
                suffix = " (manual override)" if effective and override else "" if not effective else " (no override)"
                cells.append(_value(value) + suffix)
            yield (("Effective | " if effective else "Original AI | ") + label, *cells)


def export_xlsx(release: Release) -> bytes:
    output = BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Released shortlist"
    for row in [("Field", "Captured value"), *_rows(release)]:
        _append_literal_excel_row(sheet, row)
    # Styling only: the sheet remains an exact field/value rendering of the
    # selected release, with all cells explicitly stored as literal strings.
    _style_excel_header(sheet)
    _style_excel_page(sheet)
    sheet.column_dimensions["A"].width = 34
    sheet.column_dimensions["B"].width = 90

    # A candidate-per-row index complements, but does not replace, the full
    # field/value evidence sheet. Values come only from this validated release.
    overview = workbook.create_sheet("Candidate overview")
    _append_literal_excel_row(overview, ("Release version", "Release ID", "Candidate source", "Candidate ID",
        "Candidate label", "Recruiter note", "Original AI overall score", "Original AI coverage",
        "Recruiter-adjusted overall score", "Recruiter-adjusted coverage", "Assessment model",
        "Interview records captured", "Psychometric assessments captured"))
    for item in release.items:
        assessment = item.assessment
        _append_literal_excel_row(overview, (
            str(release.version), str(release.release_id), "APPLY" if item.kind == "apply" else "HUNT (title unverified)",
            str(item.id), item.label, item.note,
            _value(assessment.overall_score) if assessment else "Not available",
            _value(assessment.coverage) if assessment else "Not available",
            _value(assessment.adjusted_overall_score) if assessment else "Not available",
            _value(assessment.adjusted_coverage) if assessment else "Not available",
            assessment.model_id if assessment and assessment.model_id is not None else "Not recorded in this release",
            str(len(item.interviews)) if item.interviews is not None else "Not captured",
            str(len(item.psychometric)) if item.psychometric is not None else "Not captured"))
    _style_excel_header(overview)
    _style_excel_page(overview, wide=True)
    overview.auto_filter.ref = overview.dimensions
    for column in overview.columns:
        overview.column_dimensions[column[0].column_letter].width = 26

    # Keep each competency associated with its captured candidate, framework,
    # score and evidence. This adds no live reads or derived scoring.
    details = workbook.create_sheet("Competency evidence")
    _append_literal_excel_row(details, ("Release version", "Release ID", "Candidate source", "Candidate ID",
        "Candidate label", "Framework revision", "Competency", "Definition", "Captured weight",
        "Original AI score", "Effective score", "Override event", "Override reason", "AI rationale",
        "Evidence sources and quotes", "Missing information", "Override actor", "Override recorded at"))
    for item in release.items:
        assessment = item.assessment
        if assessment is None:
            continue
        entries = {entry.competency_name: entry for entry in assessment.assessment_result.competencies}
        overrides = {entry.competency_name: entry for entry in assessment.overrides}
        for competency in assessment.framework.competencies:
            result = entries[competency.name]
            override = overrides.get(competency.name)
            evidence = []
            for entry in result.evidence:
                source = {"cv": "Submitted CV", "screening": f"Screening answer {entry.question_id}",
                          "recruiter_submitted_unverified": "Recruiter-submitted evidence (unverified)"}[entry.source]
                evidence.append(f"{source}: {entry.quote}")
            _append_literal_excel_row(details, (
                str(release.version), str(release.release_id), "APPLY" if item.kind == "apply" else "HUNT (title unverified)",
                str(item.id), item.label, str(assessment.competency_revision), competency.name,
                competency.description, str(competency.weight), _value(result.score),
                _value(override.score if override else result.score), str(override.event_id) if override else "None",
                override.reason if override and override.reason is not None else "Not captured" if override else "None",
                result.rationale, "\n".join(evidence) if evidence else "None supplied",
                "\n".join(result.missing_evidence) if result.missing_evidence else "None reported",
                str(override.actor_id) if override and override.actor_id else "Not captured" if override else "None",
                override.created_at.isoformat() if override and override.created_at else "Not captured" if override else "None"))
    _style_excel_header(details)
    _style_excel_page(details, wide=True)
    details.auto_filter.ref = details.dimensions
    for column in details.columns:
        details.column_dimensions[column[0].column_letter].width = 30

    comparison = workbook.create_sheet("Candidate comparison")
    for row in _comparison_rows(release):
        _append_literal_excel_row(comparison, row)
    _style_excel_header(comparison)
    _style_excel_page(comparison, wide=True)
    comparison.freeze_panes = "B2"
    comparison.column_dimensions["A"].width = 50
    for column in list(comparison.columns)[1:]:
        comparison.column_dimensions[column[0].column_letter].width = 28
    try:
        workbook.save(output)
        if output.tell() > MAX_EXPORT_BYTES:
            # Preserve previously exportable detailed workbooks at the limit.
            workbook.remove(comparison)
            output = BytesIO()
            workbook.save(output)
    except (ValueError, TypeError) as exc:
        raise ExportError("Released snapshot contains text unsupported by Excel.") from exc
    return _finish_export(output.getvalue())


def export_pdf(release: Release) -> bytes:
    # ReportLab dynamically subsets globally registered fonts. Serialize
    # rendering so concurrent requests cannot cross-contaminate font state.
    with _PDF_RENDER_LOCK:
        try:
            return _export_pdf_locked(release)
        except ExportError as exc:
            if exc.status != 413:
                raise
            # Preserve exports that fit the original detailed-only limits.
            return _export_pdf_locked(release, include_overview=False)


def _pdf_overview(release: Release):
    """A compact overview of saved values; never infer a score or evidence."""
    rows = [("Shortlist overview", "Captured values for recruiter review; people make decisions."),
            ("Comparison note", "Frameworks, evidence and coverage may differ; review captured details.")]
    for index, item in enumerate(release.items, 1):
        source = "APPLY" if item.kind == "apply" else "HUNT (title unverified)"
        rows.append((f"Summary candidate {index}", f"{item.label} | {source}"))
        if item.assessment is None:
            rows.append(("Assessment", "No saved AI assessment. AI scores and evidence unavailable."))
            continue
        assessment = item.assessment
        rows.extend([
            ("Original AI overall / coverage", f"{_value(assessment.overall_score)} / {assessment.coverage}%"),
            ("Effective overall / coverage", f"{_value(assessment.adjusted_overall_score)} / {assessment.adjusted_coverage}%"),
            ("Assessment model", assessment.model_id if assessment.model_id is not None else "Not recorded in this release"),
            ("Captured framework revision", str(assessment.competency_revision)),
        ])
        if assessment.model_id == "fictional-mock-only":
            rows.append(("Assessment provenance", "FICTIONAL MOCK - NOT A REAL AI ASSESSMENT"))
    rows.append(("Captured details", "The complete release evidence follows."))
    return rows


def _heading_font(text, bold_font):
    # If an installed bold face has narrower coverage, retain the validated
    # regular face rather than rejecting snapshot text it can already render.
    return PDF_BOLD_FONT if all(ord(ch) in bold_font.face.charWidths for ch in text) else PDF_FONT


def _export_pdf_locked(release: Release, *, include_overview=True) -> bytes:
    details = _rows(release)
    rows = details[:8] + _pdf_overview(release) + details[8:] if include_overview else details
    text = "\n".join(f"{key}: {value}" for key, value in rows)
    if len(text) > MAX_PDF_CHARACTERS:
        raise ExportError("Released snapshot is too large for PDF export.", 413)
    try:
        if PDF_FONT not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(PDF_FONT, str(Path(reportlab_file).parent / "fonts" / "Vera.ttf")))
        if PDF_BOLD_FONT not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(PDF_BOLD_FONT, str(Path(reportlab_file).parent / "fonts" / "VeraBd.ttf")))
        if PDF_BRAND_FONT not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(PDF_BRAND_FONT, str(REPORT_BRAND_FONT)))
        font = pdfmetrics.getFont(PDF_FONT)
        if any((ord(ch) not in font.face.charWidths) for ch in text if ch != "\n"):
            raise ExportError("Released snapshot contains characters unsupported by PDF export.")
        bold_font = pdfmetrics.getFont(PDF_BOLD_FONT)
        output = BytesIO()
        pdf = canvas.Canvas(output, pagesize=A4, pageCompression=1)
        width, height = A4
        margin, line_height, pages = 40, 13, 1
        top, bottom = height - 84, 52

        def page_frame(number):
            # These fixed brand labels are separate from the captured content;
            # never infer a client, role, score or identity for an old release.
            pdf.setFillColor(HexColor("#0e1428"))
            pdf.rect(0, height - 60, width, 60, fill=1, stroke=0)
            pdf.setFillColor(HexColor("#f96167"))
            pdf.rect(0, height - 63, width, 3, fill=1, stroke=0)
            pdf.setFillColor(HexColor("#f5ebd9"))
            # The tracked asset is byte-identical to the approved logo. Scale
            # it proportionally and leave all image content unaltered.
            pdf.drawImage(str(REPORT_LOGO), width - margin - 54, height - 58,
                          width=54, height=54, preserveAspectRatio=True, mask="auto")
            # This Latin-only brand font is restricted to these fixed ASCII
            # labels. User-provided snapshot text always uses checked Vera.
            pdf.setFont(PDF_BRAND_FONT, 10)
            pdf.drawString(margin, height - 26, "AI by AI | Released shortlist")
            pdf.setFont(PDF_BRAND_FONT, 8)
            pdf.drawString(margin, height - 42, "Prepared by Anam Irfan")
            pdf.setFillColor(HexColor("#0e1428"))
            pdf.setFont(PDF_BRAND_FONT, 8)
            pdf.drawString(margin, 26, "Prepared by Anam Irfan")
            pdf.drawRightString(width - margin, 26, f"Page {number}")
            pdf.setFont(PDF_FONT, 9)

        def ensure_room(min_lines=1):
            nonlocal pages, y
            if y - (min_lines - 1) * line_height < bottom:
                pages += 1
                if pages > MAX_PDF_PAGES:
                    raise ExportError("Released snapshot is too large for PDF export.", 413)
                pdf.showPage()
                page_frame(pages)
                y = top

        pdf.setTitle("AI by AI released shortlist")
        page_frame(pages)
        y = top
        for key, value in rows:
            # Give each candidate and competency a visible heading while
            # keeping the existing captured field/value text in the PDF.
            for line_index, logical_line in enumerate(f"{key}: {value}".split("\n")):
                line = logical_line
                first_segment = True
                while line:
                    heading = include_overview and (key in ("Shortlist overview", "Captured details", "Candidate source", "Competency") or key.startswith("Summary candidate "))
                    ensure_room(2 if heading and line_index == 0 and first_segment else 1)
                    font_name = _heading_font(logical_line, bold_font) if heading else PDF_FONT
                    pdf.setFont(font_name, 9)
                    low, high = 1, min(len(line), 512)
                    while low < high:
                        mid = (low + high + 1) // 2
                        if pdfmetrics.stringWidth(line[:mid], font_name, 9) <= width - 2 * margin:
                            low = mid
                        else:
                            high = mid - 1
                    if key in ("Candidate source", "Shortlist overview", "Captured details") and line_index == 0 and first_segment:
                        pdf.setFillColor(HexColor("#0e1428"))
                        pdf.roundRect(margin - 4, y - 3, width - 2 * margin + 8, 13, 2, fill=1, stroke=0)
                        pdf.setFillColor(HexColor("#f5ebd9"))
                    elif key == "Competency" and line_index == 0 and first_segment:
                        pdf.setFillColor(HexColor("#9c2936"))
                    else:
                        pdf.setFillColor(HexColor("#0e1428"))
                    pdf.drawString(margin, y, line[:low]); line = line[low:]; y -= line_height
                    first_segment = False
                if not logical_line:
                    ensure_room()
                    y -= line_height
        pdf.save()
        return _finish_export(output.getvalue())
    except ExportError:
        raise
    except (ValueError, TypeError, OSError, TTFError) as exc:
        raise ExportError("Released snapshot could not be rendered as PDF.") from exc
