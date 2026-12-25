import json
import logging
import os
import re
import unicodedata
from decimal import Decimal

from uuid import UUID, uuid4

import httpx

from fastapi import HTTPException, Request



from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from starlette.datastructures import UploadFile
from hunt_search import normalize_profile_url
from candidate_cv_format import MAX_CV_BYTES, PDF_MIME, DOCX_MIME, validate_cv


logger = logging.getLogger(__name__)

CV_BUCKET = "talent-candidate-cvs"

MAX_REQUEST_BYTES = 11 * 1024 * 1024


def optional_candidate_contact(value, kind):
    """Validate candidate-supplied contact facts without fetching or scoring them."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid candidate detail.")
    value = value.strip()
    if not value:
        return None
    if kind == "mobile_number":
        if not re.fullmatch(r"[0-9+(). \-]{5,32}", value) or sum(ch.isascii() and ch.isdigit() for ch in value) < 5:
            raise ValueError("Invalid mobile number.")
        return value
    if kind == "linkedin_url":
        canonical = normalize_profile_url(value)
        if canonical is None:
            raise ValueError("Invalid LinkedIn profile URL.")
        return canonical
    if kind in ("current_location", "work_status"):
        if len(value) > 160 or any(unicodedata.category(ch) in ("Cc", "Cf") for ch in value):
            raise ValueError("Invalid candidate detail.")
        return value
    raise ValueError("Invalid candidate detail type.")


class CandidateAnswer(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    question_id: int = Field(
        strict=True,
        ge=1,
        le=20,
    )

    answer: str = Field(
        min_length=1,
        max_length=3000,
    )


class CandidateSubmission(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    name: str = Field(
        min_length=1,
        max_length=160,
    )

    email: EmailStr = Field(max_length=320)

    answers: list[CandidateAnswer] = Field(
        min_length=1,
        max_length=20,
    )

    current_salary: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"), max_digits=12, decimal_places=2)
    expected_salary: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"), max_digits=12, decimal_places=2)
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    salary_period: str | None = Field(default=None, pattern=r"^(monthly|annual)$")
    notice_period_days: int | None = Field(default=None, ge=0, le=3650)
    mobile_number: str | None = Field(default=None, max_length=32)
    current_location: str | None = Field(default=None, max_length=160)
    linkedin_url: str | None = Field(default=None, max_length=150)
    work_status: str | None = Field(default=None, max_length=160)

    @field_validator("mobile_number", "current_location", "linkedin_url", "work_status", mode="before")
    @classmethod
    def contact_input(cls, value, info):
        return optional_candidate_contact(value, info.field_name)

    @field_validator("current_salary", "expected_salary", mode="before")
    @classmethod
    def salary_input(cls, value):
        if value is None or value == "":
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", value):
            raise ValueError("Invalid salary amount.")
        return value

    @field_validator("salary_currency", "salary_period", mode="before")
    @classmethod
    def optional_text(cls, value):
        return None if value is None or value == "" else value

    @field_validator("notice_period_days", mode="before")
    @classmethod
    def notice_input(cls, value):
        if value is None or value == "":
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,4}", value):
            raise ValueError("Invalid notice period.")
        return value

    @model_validator(mode="after")
    def salary_context(self):
        has_amount = self.current_salary is not None or self.expected_salary is not None
        if has_amount != (self.salary_currency is not None and self.salary_period is not None) or (not has_amount and (self.salary_currency is not None or self.salary_period is not None)):
            raise ValueError("Salary currency and period must accompany an amount.")
        return self


def candidate_service_headers():
    if os.getenv(
        "CANDIDATE_APPLICATIONS_ENABLED"
    ) != "true":
        raise HTTPException(
            503,
            "Application submission is unavailable.",
        )

    key = os.getenv(
        "SUPABASE_CANDIDATE_SERVICE_KEY",
        "",
    ).strip()

    if not key:
        raise HTTPException(
            503,
            "Application submission is unavailable.",
        )

    headers = {"apikey": key}

    if key.startswith("sb_secret_"):
        return headers

    if key.count(".") == 2:
        headers["Authorization"] = f"Bearer {key}"
        return headers

    raise HTTPException(
        503,
        "Application submission is unavailable.",
    )


async def parse_candidate_request(request: Request):
    from python_multipart.exceptions import MultipartParseError
    from starlette.requests import ClientDisconnect

    lengths = request.headers.getlist("content-length")
    if len(lengths) > 1:
        raise HTTPException(400, "Invalid request length.")
    raw_length = lengths[0] if lengths else ""

    if not raw_length.isascii() or not raw_length.isdecimal():
        raise HTTPException(411, "Request length is required.")

    # Check the decimal length before int conversion (bounded conversion).
    digits = raw_length.lstrip("0") or "0"
    if len(digits) > len(str(MAX_REQUEST_BYTES)):
        raise HTTPException(413, "Application upload is too large.")
    declared_length = int(digits)
    if declared_length > MAX_REQUEST_BYTES:
        raise HTTPException(413, "Application upload is too large.")

    if not request.headers.get(
        "content-type", ""
    ).lower().startswith("multipart/form-data;"):
        raise HTTPException(415, "Multipart form data is required.")

    # Bound both bytes retained and per-chunk collection overhead.
    buffer = bytearray()
    try:
        async for chunk in request.stream():
            if len(buffer) + len(chunk) > MAX_REQUEST_BYTES:
                raise HTTPException(413, "Application upload is too large.")
            buffer.extend(chunk)
    except ClientDisconnect as exc:
        raise HTTPException(400, "Incomplete application upload.") from exc

    if len(buffer) != declared_length:
        raise HTTPException(400, "Invalid request length.")

    body = bytes(buffer)
    buffer.clear()

    async def receive_body():
        nonlocal body

        content = body
        body = b""

        return {
            "type": "http.request",
            "body": content,
            "more_body": False,
        }

    bounded_request = Request(
        request.scope,
        receive_body,
    )

    expected_fields = {
        "candidate_name",
        "candidate_email",
        "answers",
        "privacy_acknowledged",
        "cv",
    }
    optional_fields = {"current_salary", "expected_salary", "salary_currency", "salary_period", "notice_period_days", "mobile_number", "current_location", "linkedin_url", "work_status"}

    try:
        async with bounded_request.form(
            max_files=1,
            max_fields=13,
            max_part_size=512 * 1024,
        ) as form:

            if (
                not expected_fields.issubset(form.keys())
                or not set(form.keys()).issubset(expected_fields | optional_fields)
                or len(form.multi_items()) != len(form.keys())
            ):
                raise HTTPException(
                    422,
                    "Invalid application fields.",
                )

            if form.get("privacy_acknowledged") != "true":
                raise HTTPException(
                    422,
                    "Privacy acknowledgement is required.",
                )

            try:
                answers = json.loads(form["answers"])

                submission = CandidateSubmission.model_validate(
                    {
                        "name": form["candidate_name"],
                        "email": form["candidate_email"],
                        "answers": answers,
                        **{key: form.get(key) for key in optional_fields},
                    }
                )

            except (
                TypeError,
                ValueError,
                ValidationError,
            ) as exc:
                raise HTTPException(
                    422,
                    "Invalid candidate details or answers.",
                ) from exc

            cv = form.get("cv")

            if not isinstance(cv, UploadFile):
                raise HTTPException(
                    422,
                    "CV upload is required.",
                )

            formats = {".pdf": ("pdf", PDF_MIME), ".docx": ("docx", DOCX_MIME)}
            suffix = next((ext for ext in formats if cv.filename and cv.filename.lower().endswith(ext)), None)
            if suffix is None or cv.content_type != formats[suffix][1]:
                raise HTTPException(
                    415,
                    "Upload a PDF or DOCX CV.",
                )

            cv_bytes = await cv.read(MAX_CV_BYTES + 1)

            if len(cv_bytes) > MAX_CV_BYTES:
                raise HTTPException(
                    413,
                    "CV must not exceed 10 MB.",
                )

            try:
                from starlette.concurrency import run_in_threadpool
                await run_in_threadpool(validate_cv, cv_bytes, formats[suffix][0])
            except ValueError:
                raise HTTPException(
                    422,
                    "Invalid or unsupported CV.",
                ) from None
    except MultipartParseError as exc:
        raise HTTPException(400, "Invalid multipart application upload.") from exc

    return submission, cv_bytes


def cleanup_uncommitted_cv(
    base: str,
    headers: dict,
    application_id: UUID,
    cv_format: str = "pdf",
):
    url = (
        base
        + "/storage/v1/object/"
        + CV_BUCKET
        + "/"
        + str(application_id)
        + "/cv." + cv_format
    )

    try:
        response = httpx.request(
            "DELETE",
            url,
            headers=headers,
            timeout=15,
        )

        if not response.is_success and response.status_code != 404:
            logger.warning(
                "CV cleanup required for %s",
                application_id,
            )

    except httpx.RequestError:
        logger.warning(
            "CV cleanup required for %s",
            application_id,
        )


def upload_and_save_candidate(
    base: str,
    headers: dict,
    token: UUID,
    submission: CandidateSubmission,
    cv_bytes: bytes,
):
    application_id = uuid4()
    cv_format = "pdf" if cv_bytes.startswith(b"%PDF-") else "docx"
    try:
        validate_cv(cv_bytes, cv_format)
    except ValueError:
        raise HTTPException(422, "Invalid or unsupported CV.") from None

    upload_url = (
        base
        + "/storage/v1/object/"
        + CV_BUCKET
        + "/"
        + str(application_id)
        + "/cv." + cv_format
    )

    try:
        uploaded = httpx.request(
            "POST",
            upload_url,
            headers={
                **headers,
                "Content-Type": PDF_MIME if cv_format == "pdf" else DOCX_MIME,
                "x-upsert": "false",
            },
            content=cv_bytes,
            timeout=20,
        )

    except httpx.RequestError as exc:
        logger.warning(
            "Uncertain CV upload for %s",
            application_id,
        )

        raise HTTPException(
            503,
            "CV upload unavailable. Please try again.",
        ) from exc

    if not uploaded.is_success:
        logger.warning(
            "CV upload failed for %s",
            application_id,
        )

        raise HTTPException(
            503,
            "CV upload unavailable. Please try again.",
        )

    try:
        saved = httpx.request(
            "POST",
            base + "/rest/v1/rpc/save_candidate_application_contact_file",
            headers=headers,
            json={
                "p_token": str(token),
                "p_application_id": str(application_id),
                "p_name": submission.name,
                "p_email": str(
                    submission.email
                ).lower(),
                "p_cv_size": len(cv_bytes),
                "p_answers": [
                    answer.model_dump()
                    for answer in submission.answers
                ],
                "p_privacy_acknowledged": True,
                "p_current_salary": str(submission.current_salary) if submission.current_salary is not None else None,
                "p_expected_salary": str(submission.expected_salary) if submission.expected_salary is not None else None,
                "p_salary_currency": submission.salary_currency,
                "p_salary_period": submission.salary_period,
                "p_notice_period_days": submission.notice_period_days,
                "p_mobile_number": submission.mobile_number,
                "p_current_location": submission.current_location,
                "p_linkedin_url": submission.linkedin_url,
                "p_work_status": submission.work_status,
                "p_cv_format": cv_format,
            },
            timeout=15,
        )

    except httpx.RequestError as exc:
        logger.warning(
            "Uncertain application save for %s",
            application_id,
        )

        raise HTTPException(
            503,
            "Application status uncertain. Please try again.",
        ) from exc

    if not saved.is_success:
        try:
            error_body = saved.json()

        except ValueError:
            error_body = None

        if (
            isinstance(error_body, dict)
            and saved.status_code in (404, 409, 422)
            and error_body.get("code")
            == f"PT{saved.status_code}"
        ):
            cleanup_uncommitted_cv(
                base,
                headers,
                application_id, cv_format,
            )

            messages = {
                404: "Application link unavailable.",
                409: "Application unavailable.",
                422: "Invalid application details or answers.",
            }

            raise HTTPException(
                saved.status_code,
                messages[saved.status_code],
            )

        logger.warning(
            "Uncertain application save for %s",
            application_id,
        )

        raise HTTPException(
            503,
            "Application submission unavailable.",
        )

    try:
        result = saved.json()

    except ValueError as exc:
        logger.warning(
            "Uncertain application save for %s",
            application_id,
        )

        raise HTTPException(
            502,
            "Application status uncertain.",
        ) from exc

    if result is False:
        cleanup_uncommitted_cv(
            base,
            headers,
            application_id, cv_format,
        )

    elif result is not True:
        logger.warning(
            "Uncertain application save for %s",
            application_id,
        )

        raise HTTPException(
            502,
            "Application status uncertain.",
        )

    return {"status": "received"}

def download_candidate_cv(
    base,
    headers,
    application_id,
    expected_size,
    cv_format="pdf",
):
    if cv_format not in ("pdf", "docx"):
        raise HTTPException(502, "Invalid CV metadata.")
    url = (
        base
        + "/storage/v1/object/authenticated/"
        + CV_BUCKET
        + "/"
        + str(application_id)
        + "/cv." + cv_format
    )

    content = bytearray()

    try:
        with httpx.stream(
            "GET",
            url,
            headers=headers,
            timeout=20,
            follow_redirects=False,
        ) as response:

            if response.status_code != 200:
                raise HTTPException(
                    502,
                    "Candidate CV unavailable.",
                )

            for chunk in response.iter_bytes(
                chunk_size=65536
            ):
                content.extend(chunk)

                if len(content) > MAX_CV_BYTES:
                    raise HTTPException(
                        502,
                        "Invalid stored CV size.",
                    )

    except httpx.RequestError as exc:
        raise HTTPException(
            503,
            "CV storage unavailable.",
        ) from exc

    if (
        len(content) != expected_size
    ):
        raise HTTPException(
            502,
            "Stored CV could not be verified.",
        )

    try:
        validate_cv(bytes(content), cv_format)
    except ValueError:
        raise HTTPException(502, "Stored CV could not be verified.") from None
    return bytes(content)
