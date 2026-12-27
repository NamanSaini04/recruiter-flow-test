"""Client and requisition API. Cloud mode uses Supabase Auth and its RLS-protected Data API."""
import collections
import ipaddress
import math
import os
import secrets
import sqlite3
import time
import unicodedata
import json
import logging
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlsplit
from fastapi import Response
from fastapi.exceptions import RequestValidationError
from m9_applicant_listing import load_applicant_page
from recruiter_setup import SetupInput, SetupRecord
import auth_email
from competency_framework import CompetencyApprovalInput
import httpx
import jwt
import hashlib
import threading
from fastapi import File, UploadFile
from jd_parser import JDParseError, MAX_FILE_SIZE, extract_jd
from jd_requirements import JDRequirements, JDExtractionInput
from jd_extractor import JDExtractionError, extract_requirements
from competency_framework import CompetencyFramework
from pydantic import ConfigDict
from screening_questionnaire import (
    ScreeningQuestionnaire,
    validate_questionnaire_for_framework,
)
from fastapi import Request

from starlette.concurrency import run_in_threadpool

from candidate_applications import (
    candidate_service_headers,
    optional_candidate_contact,
    parse_candidate_request,
    upload_and_save_candidate,
)
from candidate_cv_format import MAX_CV_BYTES, PDF_MIME, DOCX_MIME
from screening_generator import (
    ScreeningGenerationInput,
    ScreeningGenerationError,
    generate_screening_questionnaire,
)

from competency_generator import (
    CompetencyGenerationInput,
    CompetencyGenerationError,
    generate_competencies,
)
from datetime import date
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.datastructures import MutableHeaders
from pydantic import model_validator
from pydantic import ValidationError
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    EmailStr,
    SecretStr,
    StrictInt,
    StrictBool,
    StrictStr,
    field_validator,
)
from typing import Annotated, Literal

from fastapi import Query
from pydantic import AwareDatetime
from typing import Literal
from shortlist import (Draft as ShortlistDraft, Release as ShortlistRelease,
                       ShortlistSave, ShortlistReleaseInput, ExportError,
                       export_pdf, export_xlsx, ReleaseItem)
from shortlist_capture import validate_private_psychometric_version, validate_interview_capture, validate_capture_binding

from candidate_applications import (
    CandidateAnswer,
    download_candidate_cv,
)
from candidate_assessment import calculate_framework_score
from hunt_search import HuntSearchInput, HuntProviderError, normalize_profile_url, search_profiles, valid_source_title
from hunt_import import HuntImportError, MAX_FILE_BYTES as HUNT_IMPORT_FILE_BYTES, preview_hunt_import, isolated_import_enabled
from hunt_assessment import (EVIDENCE_SOURCE, normalize_hunt_evidence,
                             validate_hunt_assessment, generate_hunt_assessment)

from candidate_assessment import build_screening_evidence
from candidate_privacy_guard import CandidatePrivacyUnavailable, require_verified_candidate_inputs

from candidate_assessment_result import validate_assessment_sources

from candidate_assessment_generator import (
    CandidateAssessmentGenerationError,
    generate_candidate_assessment,
)

from candidate_cv import extract_candidate_cv_text

from candidate_assessment_result import (
    CandidateAssessmentResult,
    validate_assessment_for_framework,
)
from assessment_runtime import is_isolated_assessment_runtime
from psychometric import source_template, source_kind, validate_source_template, validate_presentation, validate_responses, score_responses
from interviews import InterviewCreate, InterviewUpdate, InterviewRecord
from interview_integrations import integration_capabilities
from manager_workspace import (InviteInput as ManagerInviteInput, RedeemInput as ManagerRedeemInput,
                               RevokeInput as ManagerRevokeInput, FeedbackInput as ManagerFeedbackInput,
                               Access as ManagerAccess, Feedback as ManagerFeedback, AuditEvent as ManagerAuditEvent,
                               OffboardingRecord as ManagerOffboardingRecord)

ROOT = Path(__file__).resolve().parents[1]
LOCAL = os.getenv("APP_MODE") == "local"
ORIGIN = os.environ["FRONTEND_ORIGIN"]


if LOCAL and (os.getenv("RAILWAY_ENVIRONMENT") or ORIGIN != "http://localhost:3000"):
    raise RuntimeError("Local mode requires the localhost frontend.")
if LOCAL:
    SECRET = secrets.token_urlsafe(48)
    PASSWORD = os.environ["DEMO_PASSWORD"]
    DB = os.environ.get("DEMO_DB", str(ROOT / "demo.sqlite3"))
else:
    BASE = os.environ["SUPABASE_URL"].rstrip("/")
    KEY = os.environ["SUPABASE_PUBLISHABLE_KEY"]
    if not BASE.startswith("https://") and not is_isolated_assessment_runtime(BASE, ORIGIN):
        raise RuntimeError("SUPABASE_URL must use HTTPS.")

app = FastAPI(
    title="AI by AI | Requisitions",
    docs_url=None,
    redoc_url=None,
    swagger_ui_oauth2_redirect_url=None,
)
app.add_middleware(CORSMiddleware, allow_origins=[ORIGIN], allow_headers=["Authorization","Content-Type"],
                   allow_methods=["GET","POST","PUT","PATCH"])

# Serve a pinned Swagger UI from this origin. The tester middleware in staging
# continues to guard the documentation and every one of these asset paths.
SWAGGER_ASSETS = {
    "swagger-ui-bundle.js": "application/javascript",
    "swagger-ui.css": "text/css",
    "favicon-32x32.png": "image/png",
    "initializer.js": "application/javascript",
}
SWAGGER_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'none'"
)


@app.get("/docs", include_in_schema=False)
def swagger_documentation():
    # Relative URLs preserve a trusted ASGI root_path without reflecting a
    # caller-controlled host or injecting values into the document.
    return HTMLResponse('''<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI by AI API documentation</title>
<link rel="icon" href="./_docs/favicon-32x32.png">
<link rel="stylesheet" href="./_docs/swagger-ui.css">
</head><body><div id="swagger-ui">API documentation could not load. Ask your administrator to check the local documentation assets.</div>
<script defer src="./_docs/swagger-ui-bundle.js"></script>
<script defer src="./_docs/initializer.js"></script></body></html>''',
                        headers={"Content-Security-Policy": SWAGGER_CSP})


@app.get("/redoc", include_in_schema=False)
def redoc_documentation():
    # Preserve the documented path without loading ReDoc from a third party.
    return RedirectResponse("./docs", status_code=307)


@app.get("/_docs/{asset}", include_in_schema=False)
def swagger_asset(asset: str):
    content_type = SWAGGER_ASSETS.get(asset)
    if content_type is None:
        raise HTTPException(404, "Not found.")
    return FileResponse(Path(__file__).resolve().parent / "swagger_ui" / asset,
                        media_type=content_type)


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
# Keep recruiter identity tokens and candidate assessment capabilities
# distinct in OpenAPI. Both retain the same runtime Bearer parsing.
bearer = HTTPBearer(
    scheme_name="RecruiterJWT",
    bearerFormat="JWT",
    description="Recruiter access token from sign-in; enter the token without a Bearer prefix.",
    auto_error=False,
)
psychometric_bearer = HTTPBearer(
    scheme_name="PsychometricCapability",
    description="Candidate assessment capability, not a recruiter access token.",
    auto_error=False,
)
DEMO_ID = "4a96ad91-eeaf-4bbb-b438-aae2e6fdbb56"

# Baseline HTTP security headers for API responses.
def apply_security_headers(headers):
    headers["Cache-Control"] = "no-store"
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "no-referrer"


class HuntSearchBodyLimitMiddleware:
    """Bound HUNT JSON before FastAPI reads or validates it, including chunked bodies."""
    MAX_BYTES = 8192

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        parts = scope.get("path", "").split("/")
        is_post = scope["type"] == "http" and scope["method"] == "POST"
        is_search = (is_post
                     and len(parts) == 7 and parts[1] == "clients" and parts[3] == "jobs"
                     and parts[5:] == ["hunt", "search"])
        is_hunt_import_commit = (is_post and len(parts) == 8 and parts[1:2] == ["clients"]
                                 and parts[3:4] == ["jobs"] and parts[5:] in (["hunt", "import", "commit"], ["hunt", "import", "recovery"]))
        is_hunt_recovery_item = (is_post and len(parts) == 11 and parts[1:2] == ["clients"] and parts[3:4] == ["jobs"]
                                 and parts[5:8] == ["hunt", "import", "recovery"] and parts[9] == "items")
        is_hunt_assessment = (is_post and len(parts) == 9 and parts[1] == "clients" and parts[3] == "jobs"
                              and parts[5:7] == ["hunt", "candidates"] and parts[8] == "assessment")
        is_apply_assessment = (is_post and len(parts) == 9 and parts[1] == "clients" and parts[3] == "jobs"
                               and parts[5] == "applications" and parts[7:] == ["assessment", "generate"])
        is_shortlist_draft = (scope["type"] == "http" and scope["method"] == "PUT" and len(parts) == 7
                              and parts[1] == "clients" and parts[3] == "jobs" and parts[5:] == ["shortlist", "draft"])
        is_shortlist_release = (is_post and parts[1:2] == ["clients"] and parts[3:4] == ["jobs"]
                                and ((len(parts) == 7 and parts[5:] == ["shortlist", "releases"]) or
                                     (len(parts) == 8 and parts[5:] == ["shortlist", "releases", "reconcile"])))
        is_reviewed_release = (is_post and parts[1:2] == ["clients"] and parts[3:4] == ["jobs"]
                               and len(parts) == 8 and parts[5:] == ["shortlist", "releases", "reviewed"])
        is_shortlist_review = (is_post and parts[1:2] == ["clients"] and parts[3:4] == ["jobs"]
                               and len(parts) == 7 and parts[5:] == ["shortlist", "review"])
        is_bulk_create = (is_post and len(parts) == 6 and parts[1:2] == ["clients"]
                          and parts[3:4] == ["jobs"] and parts[5] == "bulk-assessments")
        is_bulk_cancel = (is_post and len(parts) == 8 and parts[1:2] == ["clients"]
                          and parts[3:4] == ["jobs"] and parts[5] == "bulk-assessments" and parts[7] in ("cancel", "reconcile"))
        is_psychometric = (is_post and (parts[1:3] == ["psychometric", "candidate"]
                            or (parts[1:2] == ["clients"] and parts[3:4] == ["jobs"] and parts[5:6] == ["psychometric"])))
        is_interview = (is_post and parts[1:2] == ["clients"] and parts[3:4] == ["jobs"]
                        and parts[5:6] == ["interviews"])
        is_manager = (is_post and (parts[1:2] == ["manager"] or
                      (parts[1:2] == ["clients"] and parts[3:4] == ["jobs"]
                       and parts[5:6] == ["manager-invitations"])))
        is_score_preview = (is_post and len(parts) == 7 and parts[1] == "clients" and parts[3] == "jobs" and parts[5:] == ["comparison", "overall-preview"])
        is_module9_access = is_post and parts[1:3] == ["module9", "access"]
        is_module9_stage = is_post and parts[1:3] == ["module9", "stage-settings"]
        is_module9_interviewer = is_post and parts[1:3] == ["module9", "interviewer"]
        route_path = scope.get("path", "")
        root_path = scope.get("root_path", "").rstrip("/")
        if root_path and route_path.startswith(root_path + "/"):
            route_path = route_path[len(root_path):]
        is_recruiter_setup = scope["type"] == "http" and scope["method"] == "PUT" and route_path.rstrip("/") == "/recruiter/setup"
        if not (is_search or is_hunt_import_commit or is_hunt_recovery_item or is_hunt_assessment or is_apply_assessment or is_shortlist_draft or is_shortlist_release or is_reviewed_release or is_shortlist_review or is_bulk_create or is_bulk_cancel or is_psychometric or is_interview or is_manager or is_module9_access or is_module9_stage or is_module9_interviewer or is_score_preview or is_recruiter_setup):
            await self.app(scope, receive, send)
            return
        max_bytes = 4096 if is_module9_stage or is_score_preview or is_recruiter_setup or is_hunt_recovery_item else 131072 if is_interview or is_reviewed_release else 65536 if is_hunt_import_commit or is_hunt_assessment or is_shortlist_draft or is_bulk_create or is_psychometric or is_manager or is_module9_interviewer else self.MAX_BYTES
        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > max_bytes:
                await JSONResponse({"detail": "Request is too large."}, status_code=413)(scope, receive, send)
                return
            if chunk:
                chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        delivered = False
        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        await self.app(scope, replay, send)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_security_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                apply_security_headers(headers)

            await send(message)

        await self.app(
            scope,
            receive,
            send_with_security_headers
        )


app.add_middleware(HuntSearchBodyLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
class SafeServerErrorFilter(logging.Filter):
    recruiter_safe_server_errors = True

    def filter(self, record):
        if record.levelno < logging.ERROR:
            return True

        event = "runtime_failure"

        if isinstance(record.msg, str):
            if record.msg.startswith(
                "Exception in ASGI application"
            ):
                event = "request_exception"

            elif record.msg.startswith(
                "Exception in 'lifespan' protocol"
            ):
                event = "lifespan_exception"

        exception_name = "unknown"

        if record.exc_info:
            name = getattr(
                record.exc_info[0],
                "__name__",
                "",
            )

            if name in {
                "RuntimeError",
                "ValueError",
                "TypeError",
                "KeyError",
                "AttributeError",
                "TimeoutError",
                "OSError",
                "ConnectionError",
            }:
                exception_name = name
            else:
                exception_name = "other"

        record.msg = (
            f"server_error event={event} "
            f"exception={exception_name}"
        )

        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None

        return True


def install_safe_server_error_logging():
    logger = logging.getLogger("uvicorn.error")

    if not any(
        getattr(existing, "recruiter_safe_server_errors", False)
        for existing in logger.filters
    ):
        logger.addFilter(SafeServerErrorFilter())

SAFE_LIBRARY_LOGGER = logging.getLogger(
    "uvicorn.recruiter_library"
)

SENSITIVE_LIBRARY_NAMESPACES = (
    "httpx",
    "httpcore",
    "openai",
    "pypdf",
    "python_multipart",
    "multipart",
)


class SafeLibraryLogHandler(logging.Handler):
    def __init__(self, library):
        super().__init__(level=logging.WARNING)
        self.library = library

    def emit(self, record):
        if record.levelno >= logging.CRITICAL:
            level = logging.CRITICAL
        elif record.levelno >= logging.ERROR:
            level = logging.ERROR
        else:
            level = logging.WARNING

        safe_message = (
            f"library_event library={self.library}"
        )

        record.msg = safe_message
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        record.message = safe_message

        SAFE_LIBRARY_LOGGER.log(
            level,
            safe_message,
        )


def normalize_library_children(logger):
    for child in logger.getChildren():
        for handler in list(child.handlers):
            child.removeHandler(handler)

        child.setLevel(logging.NOTSET)
        child.propagate = True

        normalize_library_children(child)


def configure_safe_library_logging():
    for namespace in SENSITIVE_LIBRARY_NAMESPACES:
        logger = logging.getLogger(namespace)

        for handler in list(logger.handlers):
            logger.removeHandler(handler)

        logger.setLevel(logging.WARNING)
        logger.propagate = False

        logger.addHandler(
            SafeLibraryLogHandler(namespace)
        )

        normalize_library_children(logger)


configure_safe_library_logging()
install_safe_server_error_logging()
SAFE_ACCESS_LOGGER = logging.getLogger(
    "uvicorn.recruiter_access"
)

SAFE_HTTP_METHODS = {
    "GET", "POST", "PUT", "PATCH",
    "DELETE", "HEAD", "OPTIONS",
}

SAFE_DIRECT_ACCESS_PATHS = {
    "/",
    "/health",
    "/login",
    "/signup",
    "/workspace",
    "/apply",
    "/clients",
    "/session",
    "/logout",
    "/tester-access",
    "/invitation",
    "/invitation/app.js",
    "/invitation/accept",
    "/invitation/password",
    "/invitation/login",
    "/invitation/logout",
    "/docs",
    "/redoc",
    "/openapi.json",
}


class SafeAccessLogMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope.get("recruiter.safe_access_log")
        ):
            await self.app(scope, receive, send)
            return

        scope["recruiter.safe_access_log"] = True

        method = scope.get("method", "")

        if method not in SAFE_HTTP_METHODS:
            method = "OTHER"

        status = 500

        async def capture_status(message):
            nonlocal status

            if message["type"] == "http.response.start":
                status = message["status"]

            await send(message)

        try:
            await self.app(scope, receive, capture_status)

        finally:
            route = getattr(
                scope.get("route"),
                "path",
                None,
            )

            if not isinstance(route, str):
                path = scope.get("path", "")

                route = (
                    path
                    if path in SAFE_DIRECT_ACCESS_PATHS
                    else "<unmatched>"
                )

            SAFE_ACCESS_LOGGER.info(
                "%s %s %d",
                method,
                route,
                status,
            )


app.add_middleware(SafeAccessLogMiddleware)

VALIDATION_MESSAGES = {
    "missing": "Required field is missing.",
    "string_type": "A text value is required.",
    "string_too_short": "Text is too short.",
    "string_too_long": "Text is too long.",
    "string_pattern_mismatch": "Invalid text format.",
    "int_type": "An integer is required.",
    "int_parsing": "An integer is required.",
    "bool_type": "A boolean value is required.",
    "list_type": "A list is required.",
    "dict_type": "An object is required.",
    "uuid_parsing": "Invalid identifier.",
    "uuid_type": "Invalid identifier.",
    "extra_forbidden": "Unexpected field.",
    "json_invalid": "Invalid JSON request.",
    "greater_than_equal": "Value is below the allowed range.",
    "less_than_equal": "Value exceeds the allowed range.",
    "literal_error": "Unsupported value.",
    "value_error": "Invalid value.",
}


SAFE_VALIDATION_FIELDS = {
    "email",
    "password",
    "name",
    "title",
    "location",
    "client_id",
    "job_id",
    "application_id",
    "token",
    "token_hash",
    "job_description",
    "hiring_manager_notes",
    "competency_framework",
    "questionnaire",
    "expected_revision",
    "expected_competency_revision",
    "expected_screening_revision",
    "limit",
    "offset",
    "file",
    "cv",
    "answers",
}


@app.exception_handler(RequestValidationError)
async def safe_validation_error_handler(request, exc):
    details = []

    for error in exc.errors():
        error_type = error.get("type")

        if error_type not in VALIDATION_MESSAGES:
            error_type = "validation_error"

        location = error.get("loc", ())
        safe_location = []

        if location and location[0] in {
            "body", "path", "query", "header", "cookie"
        }:
            safe_location.append(location[0])

            if (
                len(location) > 1
                and location[1] in SAFE_VALIDATION_FIELDS
                and error_type != "extra_forbidden"
            ):
                safe_location.append(location[1])

        details.append({
            "type": error_type,
            "loc": safe_location,
            "msg": VALIDATION_MESSAGES.get(
                error_type,
                "Invalid request value.",
            ),
        })

    response = JSONResponse(
        status_code=422,
        content={"detail": details},
    )

    apply_security_headers(response.headers)

    return response

@app.exception_handler(Exception)
async def unexpected_error_handler(request, exc):
    response = JSONResponse(
        status_code=500,
        content={"detail": "Internal server error."},
    )

    apply_security_headers(response.headers)
    return response
class Login(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class Client(BaseModel):
    name: Label





class Role(BaseModel):
    title: Label
    location: Label
    job_description: str | None = Field(
        default=None, max_length=10000
    )
    jd_requirements: JDRequirements | None = None
    competency_framework: CompetencyFramework | None = None
    hiring_manager_notes: str | None = Field(
        default=None, max_length=5000
    )
    department: Label | None = None
    hiring_manager_name: Label | None = None
    hiring_manager_email: EmailStr | None = None
    seniority_tier: Literal[
                        "Entry", "Mid-Senior", "Executive"
                    ] | None = None

    salary_min: int | None = Field(
        default=None, ge=0, le=2147483647
    )

    salary_max: int | None = Field(
        default=None, ge=0, le=2147483647
    )

    salary_currency: str | None = Field(
        default=None, pattern=r"^[A-Z]{3}$"
    )

    salary_period: Literal[
                       "monthly", "annual"
                   ] | None = None

    employment_type: Literal[
        "Full-time",
        "Part-time",
        "Contract",
        "Temporary",
        "Internship"
    ] | None = None

    notice_period_days: int | None = Field(
        default=None, ge=0, le=2147483647
    )

    target_start_date: date | None = None

    number_of_openings: int | None = Field(
        default=None, ge=1, le=2147483647
    )


    @field_validator(
        "department",
        "hiring_manager_name",
        "hiring_manager_email",
        "seniority_tier",
        "salary_min",
        "salary_max",
        "salary_currency",
        "salary_period",
        "employment_type",
        "notice_period_days",
        "target_start_date",
        "number_of_openings",

        mode="before"
    )

    @classmethod
    def normalize_optional_fields(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def validate_salary_range(self):
        if (
                self.salary_min is not None
                and self.salary_max is not None
                and self.salary_min > self.salary_max
        ):
            raise ValueError(
                "Maximum salary must be greater than or equal to minimum salary."
            )

        return self


def cloud(method, path, token=None, **kwargs):
    headers = {"apikey": KEY}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if method in ("POST","PATCH") and path.startswith("/rest/"):
        headers["Prefer"] = "return=representation"
    try:
        response = httpx.request(method, BASE + path, headers=headers, timeout=10, **kwargs)
    except httpx.RequestError:
        raise HTTPException(503, "Database or identity service unavailable.")
    if response.is_success:
        try:
            return response.json()
        except ValueError:
            raise HTTPException(502, "Upstream response was not valid JSON.")
    if path in ("/rest/v1/rpc/get_recruiter_setup", "/rest/v1/rpc/put_recruiter_setup"):
        if response.status_code in (401, 403):
            raise HTTPException(response.status_code, "Recruiter setup is unavailable.")
        try:
            error = response.json()
        except ValueError:
            error = None
        if response.status_code in (404, 409, 422, 503) and isinstance(error, dict) and error.get("code") == f"PT{response.status_code}":
            raise HTTPException(response.status_code, "Recruiter setup could not be confirmed.")
        raise HTTPException(502, "Recruiter setup is unavailable.")
    if path.startswith(("/rest/v1/rpc/m9_access_", "/rest/v1/rpc/m9_stage_", "/rest/v1/rpc/m9_score_", "/rest/v1/rpc/m9_interview_", "/rest/v1/rpc/m9_interviewer_", "/rest/v1/rpc/m9_owner_interview")):
        if response.status_code in (401, 403):
            raise HTTPException(response.status_code, "Access management is unavailable.")
        try:
            error = response.json()
        except ValueError:
            error = None
        if (response.status_code in (404, 409, 422, 429, 503) and isinstance(error, dict)
                and error.get("code") == f"PT{response.status_code}"):
            raise HTTPException(response.status_code, "Access management could not be confirmed.")
        raise HTTPException(502, "Access management response could not be confirmed.")
    if path.startswith("/rest/v1/rpc/manager_"):
        if response.status_code in (401, 403):
            raise HTTPException(response.status_code, "Manager access is unavailable.")
        try:
            error = response.json()
        except ValueError:
            error = None
        if (response.status_code in (404, 409, 422, 429, 503) and isinstance(error, dict)
                and error.get("code") == f"PT{response.status_code}"):
            raise HTTPException(response.status_code, "Manager access could not be confirmed.")
        raise HTTPException(502, "Manager service response could not be confirmed.")
    if path in {"/rest/v1/rpc/get_shortlist_draft", "/rest/v1/rpc/save_shortlist_draft",
                "/rest/v1/rpc/release_shortlist", "/rest/v1/rpc/list_shortlist_releases",
                "/rest/v1/rpc/get_shortlist_release", "/rest/v1/rpc/get_shortlist_history",
                "/rest/v1/rpc/reconcile_shortlist_release", "/rest/v1/rpc/get_shortlist_request_result", "/rest/v1/rpc/shortlist_capture_capabilities"}:
        # PostgREST/JWT authorization failures need not have an application
        # PT code. Preserve their status without exposing upstream details.
        if response.status_code in (401, 403):
            raise HTTPException(response.status_code, "Shortlist access is unavailable.")
        if response.status_code in (404, 409, 422, 429, 503):
            try:
                error = response.json()
            except ValueError:
                error = None
            if isinstance(error, dict) and error.get("code") == f"PT{response.status_code}":
                messages = {401: "Authentication required.", 404: "Shortlist unavailable.",
                            409: "Shortlist or assessment changed. Reload before retrying.",
                            422: "Invalid or oversized shortlist.", 429: "Shortlist capacity is temporarily unavailable.",
                            503: "Shortlist functionality is unavailable."}
                raise HTTPException(response.status_code, messages[response.status_code])
        raise HTTPException(502, "Invalid shortlist service response.")
    assessment_rpcs = {
        "/rest/v1/rpc/reserve_hunt_assessment", "/rest/v1/rpc/get_hunt_assessment",
        "/rest/v1/rpc/list_hunt_assessments", "/rest/v1/rpc/override_hunt_competency_score",
        "/rest/v1/rpc/reserve_recruiter_application_assessment",
        "/rest/v1/rpc/list_recruiter_application_assessments",
        "/rest/v1/rpc/get_recruiter_application_assessment_version",
        "/rest/v1/rpc/create_bulk_assessment", "/rest/v1/rpc/get_bulk_assessment",
        "/rest/v1/rpc/list_bulk_assessments", "/rest/v1/rpc/cancel_bulk_assessment", "/rest/v1/rpc/reconcile_bulk_assessment",
        "/rest/v1/rpc/psych_list_templates", "/rest/v1/rpc/psych_assign", "/rest/v1/rpc/psych_list_assignments",
        "/rest/v1/rpc/psych_rotate_capability", "/rest/v1/rpc/psych_revoke", "/rest/v1/rpc/psych_get_assignment", "/rest/v1/rpc/psych_get_history",
        "/rest/v1/rpc/create_interview", "/rest/v1/rpc/update_interview", "/rest/v1/rpc/list_interviews",
        "/rest/v1/rpc/get_interview", "/rest/v1/rpc/get_interview_history",
    }
    if (path in {"/rest/v1/rpc/create_bulk_assessment", "/rest/v1/rpc/get_bulk_assessment",
                "/rest/v1/rpc/list_bulk_assessments", "/rest/v1/rpc/cancel_bulk_assessment", "/rest/v1/rpc/reconcile_bulk_assessment"}
        or path.startswith("/rest/v1/rpc/psych_") or path in {"/rest/v1/rpc/create_interview", "/rest/v1/rpc/update_interview",
            "/rest/v1/rpc/list_interviews", "/rest/v1/rpc/get_interview", "/rest/v1/rpc/get_interview_history"}) and response.status_code in (401, 403):
        raise HTTPException(response.status_code, "Recruiter assessment access unavailable.")
    if path in assessment_rpcs and response.status_code in (401, 404, 409, 422, 429, 503):
        try:
            error = response.json()
        except ValueError:
            error = None
        if not isinstance(error, dict) or error.get("code") != f"PT{response.status_code}":
            raise HTTPException(502, "Invalid assessment service response.")
        messages = {401: "Recruiter session expired or invalid.", 404: "Assessment unavailable.",
                    409: "Assessment changed or is already in progress. Reload before retrying.",
                    422: "Invalid assessment request.", 429: "Assessment limit reached. Try again later.",
                    503: "Assessment functionality is unavailable."}
        raise HTTPException(response.status_code, messages[response.status_code])
    if response.status_code in (400,401,403) and path.startswith("/auth/"):
        raise HTTPException(401, "Sign in again or check your credentials.")

    if path in {"/rest/v1/rpc/get_candidate_review", "/rest/v1/rpc/change_candidate_stage",
                "/rest/v1/rpc/override_candidate_score", "/rest/v1/rpc/list_hunt_candidates",
                "/rest/v1/rpc/save_hunt_candidate", "/rest/v1/rpc/get_hunt_history",
                "/rest/v1/rpc/change_hunt_stage", "/rest/v1/rpc/link_hunt_application"} and response.status_code in (401, 404, 409, 422):
        try:
            error = response.json()
        except ValueError:
            error = None
        if isinstance(error, dict) and error.get("code") == f"PT{response.status_code}":
            messages = {401: "Authentication required.", 404: "Application unavailable.",
                        409: "The review changed or the requested change is invalid. Reload and try again.",
                        422: "Invalid review request."}
            raise HTTPException(response.status_code, messages[response.status_code])
        raise HTTPException(502, "Invalid review service response.")

    if (
        path == "/rest/v1/rpc/get_latest_application_assessment"
        and response.status_code in (401, 404, 409, 422, 503)
    ):
        try:
            error_body = response.json()
        except ValueError:
            error_body = None

        if (
            isinstance(error_body, dict)
            and error_body.get("code")
            == f"PT{response.status_code}"
        ):
            messages = {
                401: "Authentication required.",
                404: "Application unavailable.",
                409: "Assessment context unavailable.",
                422: "Invalid application identifiers.",
                503: "Assessment functionality is unavailable.",
            }

            raise HTTPException(
                response.status_code,
                messages[response.status_code],
            )

        raise HTTPException(
            502,
            "Invalid assessment service response.",
        )

    if (
        path == "/rest/v1/rpc/get_application_assessment_context"
        and response.status_code in (401, 404, 409, 422, 503)
    ):
        try:
            error_body = response.json()
        except ValueError:
            error_body = None

        if (
            isinstance(error_body, dict)
            and error_body.get("code")
            == f"PT{response.status_code}"
        ):
            messages = {
                401: "Authentication required.",
                404: "Application unavailable.",
                409: "Assessment context unavailable.",
                422: "Invalid application identifiers.",
                503: "Assessment functionality is unavailable.",
            }

            raise HTTPException(
                response.status_code,
                messages[response.status_code],
            )

        raise HTTPException(
            502,
            "Invalid assessment context response.",
        )

    if (
        path == "/rest/v1/rpc/approve_competency_framework"
        and response.status_code in (401, 404, 409, 422)
    ):
        try:
            error_body = response.json()
        except ValueError:
            error_body = None

        if (
            isinstance(error_body, dict)
            and error_body.get("code")
            == f"PT{response.status_code}"
        ):
            messages = {
                401: "Authentication required.",
                404: "Requisition unavailable.",
                409: "Approval unavailable. Review the saved framework again.",
                422: "Invalid competency revision.",
            }

            detail = messages[response.status_code]

            if response.status_code == 409:
                message = error_body.get("message")

                if message in (
                    "Only draft requisitions can be approved.",
                    "Framework changed. Review it again.",
                    "A valid competency framework is required.",
                ):
                    detail = message

            raise HTTPException(
                response.status_code,
                detail,
            )
    if (
            path == "/rest/v1/rpc/save_screening_questionnaire"
            and response.status_code in (401, 404, 409, 422)
    ):
        try:
            error_body = response.json()
        except ValueError:
            error_body = None

        if (
                isinstance(error_body, dict)
                and error_body.get("code")
                == f"PT{response.status_code}"
        ):
            messages = {
                401: "Authentication required.",
                404: "Requisition unavailable.",
                409: "Requisition or questionnaire changed. Review it again.",
                422: "Invalid screening questionnaire or revision.",
            }

            raise HTTPException(
                response.status_code,
                messages[response.status_code],
            )

    if (
        path in (
            "/rest/v1/rpc/approve_screening_questionnaire",
            "/rest/v1/rpc/activate_requisition",
        )
        and response.status_code in (401, 404, 409, 422)
    ):
        try:
            error_body = response.json()

        except ValueError:
            error_body = None

        if (
            isinstance(error_body, dict)
            and error_body.get("code")
            == f"PT{response.status_code}"
        ):
            messages = {
                401: "Authentication required.",
                404: "Requisition unavailable.",
                409: "Requisition changed. Review it again.",
                422: "Invalid revision.",
            }

            detail = messages[response.status_code]

            if response.status_code == 409:
                message = error_body.get("message")

                if message in (
                    "Only draft requisitions can be edited.",
                    "Only draft requisitions can be activated.",
                    "Competency framework changed.",
                    "Screening questionnaire changed.",
                    "Approve the competency framework first.",
                    "Save a current screening questionnaire first.",
                    "Screening questionnaire requires review.",
                    "Approve the screening questionnaire first.",
                ):
                    detail = message

            raise HTTPException(
                response.status_code,
                detail,
            )

    if (
            path in ("/rest/v1/rpc/get_application_link", "/rest/v1/rpc/issue_application_link", "/rest/v1/rpc/revoke_application_link")
            and response.status_code in (401, 404, 409)
    ):
        try:
            error_body = response.json()
        except ValueError:
            error_body = None

        if (
                isinstance(error_body, dict)
                and error_body.get("code")
                == f"PT{response.status_code}"
        ):
            messages = {
                401: "Authentication required.",
                404: "Requisition unavailable.",
                409: "Activate the requisition first.",
            }

            raise HTTPException(
                response.status_code,
                messages[response.status_code],
            )


    if response.status_code == 409:
        raise HTTPException(409, "The record conflicts with an existing entry.")
    if response.status_code in (401,403,429):
        raise HTTPException(response.status_code, "Request declined by the service.")
    raise HTTPException(502, "Upstream request failed. Check service configuration.")


@app.get("/health")
def health():
    return {"status":"ok"}


# Single-process login abuse protection. A shared limiter and verified proxy
# configuration are required before relying on this across hosted workers.
class _LoginRateLimiter:
    WINDOW = 60
    PAIR_LIMIT = 5
    IP_LIMIT = 30
    MAX_IPS = 4096

    def __init__(self, *, clock=None, max_ips=MAX_IPS):
        if max_ips < 1:
            raise ValueError("max_ips must be positive")
        self._clock = time.monotonic if clock is None else clock
        self._max_ips = max_ips
        self._lock = threading.Lock()
        # Ordered by most recent admitted attempt, oldest first.
        self._history = collections.OrderedDict()

    @staticmethod
    def _ip_key(host):
        # Use only the ASGI client address. Never trust raw forwarding headers.
        # Unknown/missing addresses share one conservative bucket.
        try:
            address = ipaddress.ip_address(host)
        except (TypeError, ValueError):
            return "unknown"
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return str(address)

    def retry_after(self, host, email):
        """Admit atomically (return 0), or return whole seconds until retry."""
        ip = self._ip_key(host)
        account = hashlib.sha256(email.strip().casefold().encode("utf-8")).digest()
        with self._lock:
            now = self._clock()
            cutoff = now - self.WINDOW

            # Discard idle IP histories without scanning all active entries.
            while self._history:
                oldest_ip, oldest = next(iter(self._history.items()))
                if oldest[-1][0] > cutoff:
                    break
                del self._history[oldest_ip]

            history = self._history.get(ip)
            if history is None:
                if len(self._history) >= self._max_ips:
                    # Never evict a live quota merely to admit a new address.
                    oldest = next(iter(self._history.values()))
                    return max(1, math.ceil(oldest[-1][0] + self.WINDOW - now))
                history = collections.deque()
                self._history[ip] = history

            while history and history[0][0] <= cutoff:
                history.popleft()

            # Both budgets must have room. Only admitted attempts consume them.
            pair_times = [stamp for stamp, key in history if key == account]
            wait = 0.0
            if len(history) >= self.IP_LIMIT:
                wait = max(wait, history[0][0] + self.WINDOW - now)
            if len(pair_times) >= self.PAIR_LIMIT:
                wait = max(wait, pair_times[0] + self.WINDOW - now)
            if wait > 0:
                return max(1, math.ceil(wait))

            history.append((now, account))
            self._history.move_to_end(ip)
            return 0


_login_rate_limiter = _LoginRateLimiter()


class _AuthActionRateLimiter(_LoginRateLimiter):
    PAIR_LIMIT = 5
    IP_LIMIT = 5


_auth_action_rate_limiters = {
    action: _AuthActionRateLimiter()
    for action in ("signup", "invitation_accept", "invitation_password", "tester_access", "password_recovery_request", "password_recovery_reset", "auth_link_verify", "auth_invite_password", "recruiter_access_request")
}


def _auth_client_host(request):
    return request.client.host if request.client else None


def enforce_login_rate_limit(request, email):
    retry = _login_rate_limiter.retry_after(_auth_client_host(request), email)
    if retry:
        raise HTTPException(
            429, "Too many login attempts. Try again later.",
            headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
        )


def auth_action_retry_after(request, action):
    # Fixed internal action names. No passwords, passcodes or tokens are stored.
    return _auth_action_rate_limiters[action].retry_after(_auth_client_host(request), "")


def enforce_auth_action_limit(request, action):
    retry = auth_action_retry_after(request, action)
    if retry:
        raise HTTPException(
            429, "Too many attempts. Try again later.",
            headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
        )


class RecruiterAccessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str = Field(strict=True, min_length=1, max_length=160)
    work_email: EmailStr = Field(max_length=320)
    company_name: str = Field(strict=True, min_length=1, max_length=160)
    organisation_type: str = Field(strict=True, min_length=1, max_length=160)

    @field_validator("full_name", "company_name", "organisation_type", mode="before")
    @classmethod
    def clean_text(cls, value):
        if not isinstance(value, str):
            raise ValueError("Invalid field")
        value = value.strip()
        if not value or any(unicodedata.category(c) in ("Cc", "Cf") for c in value):
            raise ValueError("Invalid field")
        return value


@app.post("/recruiter-access-requests", status_code=202)
async def submit_recruiter_access_request(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if LOCAL or os.getenv("RECRUITER_ACCESS_REQUESTS_ENABLED") != "true":
        raise HTTPException(503, "Access requests are currently unavailable.")
    enforce_auth_action_limit(request, "recruiter_access_request")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON is required.")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > 4096:
            raise HTTPException(413, "Request is too large.")
        content.extend(chunk)
    try:
        data = RecruiterAccessRequest.model_validate_json(content)
    except (ValueError, ValidationError):
        raise HTTPException(422, "Check the request details.") from None
    try:
        key = os.getenv("SUPABASE_RECRUITER_REQUEST_SERVICE_KEY", "").strip()
        if not (key.startswith("sb_secret_") or key.count(".") == 2):
            raise HTTPException(503, "Access requests are currently unavailable.")
        headers = {"apikey": key}
        if not key.startswith("sb_secret_"):
            headers["Authorization"] = "Bearer " + key
        result = await run_in_threadpool(httpx.request, "POST", BASE + "/rest/v1/rpc/submit_recruiter_access_request",
            headers=headers, json={"p_name": data.full_name, "p_email": str(data.work_email).lower(),
            "p_company": data.company_name, "p_organisation_type": data.organisation_type},
            timeout=10, follow_redirects=False, trust_env=False)
    except httpx.RequestError:
        raise HTTPException(503, "Request could not be confirmed. Please try again.") from None
    if result.status_code == 429:
        raise HTTPException(429, "Request capacity is temporarily unavailable. Please try again later.")
    try:
        accepted = result.is_success and result.json() is True
    except ValueError:
        accepted = False
    if not accepted:
        raise HTTPException(503, "Request could not be confirmed. Please try again.")
    return {"status": "received"}


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr = Field(max_length=320)


class RecoveryReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token_hash: SecretStr = Field(min_length=32, max_length=256)
    password: SecretStr = Field(min_length=15, max_length=128)


class AuthLinkProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["signup", "invite", "magiclink", "email_change"]
    token_hash: SecretStr = Field(min_length=32, max_length=256)

    @field_validator("token_hash")
    @classmethod
    def valid_hash(cls, value):
        if not auth_email.PROOF.fullmatch(value.get_secret_value()):
            raise ValueError("Invalid link proof.")
        return value


class AuthInvitePassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=15, max_length=128)


@app.post("/auth/send-email", include_in_schema=False)
async def auth_send_email(request: Request):
    if LOCAL:
        raise HTTPException(503, "Auth email hook unavailable.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise HTTPException(413, "Auth email hook payload too large.")
        body.extend(chunk)
    try:
        event = auth_email.verify_event(bytes(body), dict(request.headers))
        for message in auth_email.messages(event, ORIGIN):
            auth_email.deliver(message)
    except auth_email.EmailHookError:
        raise HTTPException(503, "Auth email could not be delivered.") from None
    return Response(status_code=200, headers={"Cache-Control": "no-store"})


@app.post("/auth/verify-link")
def verify_auth_link(data: AuthLinkProof, request: Request, response: Response):
    enforce_auth_action_limit(request, "auth_link_verify")
    response.headers["Cache-Control"] = "no-store"
    if LOCAL:
        raise HTTPException(503, "Auth links require Supabase mode.")
    try:
        verified = httpx.post(BASE + "/auth/v1/verify", headers={"apikey": KEY},
                              json={"type": data.type, "token_hash": data.token_hash.get_secret_value()},
                              timeout=10, follow_redirects=False)
    except httpx.RequestError:
        raise HTTPException(503, "Link could not be confirmed. Try again later.") from None
    if verified.status_code in (400, 401, 403, 404, 410, 422):
        raise HTTPException(410, "This link is invalid, expired, or already used.")
    if not verified.is_success:
        raise HTTPException(503, "Link could not be confirmed. Try again later.")
    if data.type == "email_change":
        return {"status": "confirmed"}
    try:
        token = verified.json()["access_token"]
        if not isinstance(token, str) or not token.strip() or len(token) > 12000:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(502, "Identity service response could not be confirmed.") from None
    return {"access_token": token}


@app.post("/password-recovery/request", status_code=202)
def request_password_recovery(data: RecoveryRequest, request: Request, response: Response):
    enforce_auth_action_limit(request, "password_recovery_request")
    response.headers["Cache-Control"] = "no-store"
    if not LOCAL:
        try:
            # The redirect is fixed server-side and must be allowed by Supabase.
            httpx.post(BASE + "/auth/v1/recover", headers={"apikey": KEY},
                       params={"redirect_to": ORIGIN + "/reset-password"},
                       json={"email": str(data.email)}, timeout=10, follow_redirects=False)
        except httpx.RequestError:
            pass
    # Even provider errors must not reveal whether an address exists.
    return {"status": "accepted"}


@app.post("/password-recovery/reset")
def reset_password(data: RecoveryReset, request: Request, response: Response):
    enforce_auth_action_limit(request, "password_recovery_reset")
    response.headers["Cache-Control"] = "no-store"
    if LOCAL:
        raise HTTPException(503, "Password recovery is unavailable.")
    try:
        verified = httpx.post(BASE + "/auth/v1/verify", headers={"apikey": KEY},
                              json={"type": "recovery", "token_hash": data.token_hash.get_secret_value()},
                              timeout=10, follow_redirects=False)
    except httpx.RequestError:
        raise HTTPException(503, "Recovery could not be confirmed. Request a new link.") from None
    if verified.status_code in (400, 401, 403, 404, 410, 422):
        raise HTTPException(410, "This recovery link is invalid, expired, or already used. Request a new link.")
    if not verified.is_success:
        raise HTTPException(503, "Recovery could not be confirmed. Request a new link.")
    try:
        payload = verified.json()
        token = payload["access_token"]
        if not isinstance(token, str) or not token.strip() or len(token) > 12000:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(502, "Recovery could not be confirmed. Request a new link.") from None
    headers = {"apikey": KEY, "Authorization": "Bearer " + token}
    try:
        changed = httpx.put(BASE + "/auth/v1/user", headers=headers,
                            json={"password": data.password.get_secret_value()},
                            timeout=10, follow_redirects=False)
    except httpx.RequestError:
        raise HTTPException(503, "Password change could not be confirmed. Request a new link.") from None
    if not changed.is_success:
        raise HTTPException(422, "Password change was not accepted. Request a new link and choose a different password.")
    # Password update may have succeeded even if revocation cannot be confirmed.
    try:
        logout = httpx.post(BASE + "/auth/v1/logout", headers=headers,
                            params={"scope": "global"}, timeout=10, follow_redirects=False)
        revoked = logout.status_code == 204
    except httpx.RequestError:
        revoked = False
    return {"status": "updated", "sessions_revoked": revoked}


# Per-recruiter AI dispatch admission control. This is a rolling request
# quota, not a currency/token budget or an in-flight concurrency limit.
# For multiple workers/replicas the quota store must be shared.
class _AIGenerationRateLimiter:
    WINDOW = 60
    OPERATION_LIMIT = 5
    COMBINED_LIMIT = 10
    MAX_OWNERS = 4096
    OPERATIONS = frozenset(("jd", "competencies", "screening","assessment"))

    def __init__(self, *, clock=None, max_owners=MAX_OWNERS):
        if max_owners < 1:
            raise ValueError("max_owners must be positive")
        self._clock = time.monotonic if clock is None else clock
        self._max_owners = max_owners
        self._lock = threading.Lock()
        self._history = collections.OrderedDict()

    def retry_after(self, owner, operation):
        if operation not in self.OPERATIONS:
            raise ValueError("Unknown AI generation operation")
        # Use only the identity already verified by the auth dependency.
        # Never store access tokens, prompts, job descriptions or applicant data.
        key = hashlib.sha256(str(owner).encode("utf-8")).digest()
        with self._lock:
            now = self._clock()
            cutoff = now - self.WINDOW

            # Histories are ordered by last admitted dispatch. Expired idle
            # histories can be reclaimed without scanning all active owners.
            while self._history:
                oldest_key, oldest = next(iter(self._history.items()))
                if oldest[-1][0] > cutoff:
                    break
                del self._history[oldest_key]

            history = self._history.get(key)
            if history is None:
                if len(self._history) >= self._max_owners:
                    # Do not evict active quotas when the bounded store fills.
                    oldest = next(iter(self._history.values()))
                    return max(1, math.ceil(oldest[-1][0] + self.WINDOW - now))
                history = collections.deque()
                self._history[key] = history

            while history and history[0][0] <= cutoff:
                history.popleft()

            operation_times = [stamp for stamp, kind in history if kind == operation]
            wait = 0.0
            if len(history) >= self.COMBINED_LIMIT:
                wait = max(wait, history[0][0] + self.WINDOW - now)
            if len(operation_times) >= self.OPERATION_LIMIT:
                wait = max(wait, operation_times[0] + self.WINDOW - now)
            if wait > 0:
                return max(1, math.ceil(wait))

            # One atomic admission consumes both budgets even if AI fails.
            history.append((now, operation))
            self._history.move_to_end(key)
            return 0


_ai_generation_rate_limiter = _AIGenerationRateLimiter()


def enforce_ai_generation_rate_limit(user, operation):
    owner, _ = user
    retry = _ai_generation_rate_limiter.retry_after(owner, operation)
    if retry:
        raise HTTPException(
            429, "Too many AI generation requests. Try again later.",
            headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
        )


# Public candidate entry points use independent, bounded, process-local
# admission budgets. For hosted replicas use shared enforcement and verified
# proxy configuration. No raw link tokens, CVs or candidate data are retained.
class _PublicRequisitionReadLimiter(_LoginRateLimiter):
    PAIR_LIMIT = 60
    IP_LIMIT = 60


class _PublicApplicationSubmitLimiter(_LoginRateLimiter):
    PAIR_LIMIT = 5
    IP_LIMIT = 20


_public_requisition_read_limiter = _PublicRequisitionReadLimiter()
_public_application_submit_limiter = _PublicApplicationSubmitLimiter()


def enforce_public_requisition_read_limit(request: Request, token: UUID):
    require_application_link_mode()
    # One quota across all destination links for this peer IP.
    retry = _public_requisition_read_limiter.retry_after(
        _auth_client_host(request), "public-read"
    )
    if retry:
        raise HTTPException(
            429, "Too many requisition requests. Try again later.",
            headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
        )


def enforce_public_application_submit_limit(request: Request, token: UUID):
    # The existing limiter hashes the canonical link UUID and atomically
    # enforces both IP/link and aggregate IP quotas.
    retry = _public_application_submit_limiter.retry_after(
        _auth_client_host(request), str(token)
    )
    if retry:
        raise HTTPException(
            429, "Too many application attempts. Try again later.",
            headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
        )


@app.post("/session")
def sign_in(data: Login, request: Request):
    enforce_login_rate_limit(request, data.email)
    if LOCAL:
        if data.email != "demo@example.test" or not secrets.compare_digest(data.password.encode(), PASSWORD.encode()):
            raise HTTPException(401, "Check the demo credentials.")
        token = jwt.encode(
            {"sub": DEMO_ID, "aud": "local-demo",
             "exp": int(time.time()) + 3600, "jti": str(uuid4())},
            SECRET, algorithm="HS256",
        )
    else:
        payload = cloud("POST", "/auth/v1/token?grant_type=password", json=data.model_dump())
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise HTTPException(502, "Invalid identity service response.")
    return {"access_token":token}


def identity(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if not credentials:
        raise HTTPException(401, "Sign in first.")
    token = credentials.credentials
    if LOCAL:
        try:
            owner = jwt.decode(
                token, SECRET, algorithms=["HS256"], audience="local-demo",
                options={"require": ["exp", "sub"]},
            )["sub"]
            if _demo_token_revoked(token):
                raise jwt.InvalidTokenError("Session revoked.")
        except jwt.InvalidTokenError:
            raise HTTPException(401, "Session expired or invalid.")
    else:
        payload = cloud("GET", "/auth/v1/user", token)
        owner = payload.get("id") if isinstance(payload, dict) else None
        if not isinstance(owner, str) or not owner.strip():
            raise HTTPException(502, "Invalid identity service response.")
    return owner, token


@app.post("/auth/invite-password")
def set_auth_invite_password(data: AuthInvitePassword, request: Request, user=Depends(identity)):
    enforce_auth_action_limit(request, "auth_invite_password")
    if LOCAL:
        raise HTTPException(503, "Auth invitations require Supabase mode.")
    try:
        changed = httpx.put(BASE + "/auth/v1/user", headers={"apikey": KEY, "Authorization": "Bearer " + user[1]},
                            json={"password": data.password.get_secret_value()},
                            timeout=10, follow_redirects=False)
    except httpx.RequestError:
        raise HTTPException(503, "Password could not be set. Try again later.") from None
    if not changed.is_success:
        raise HTTPException(422, "Password could not be set. Choose a different password.")
    return {"status": "updated"}


# Offline demo tokens use a process-local signing key. Keep revocations
# in the same process, and discard them when their JWTs expire.
_demo_revocations = {}
_demo_revocations_lock = threading.Lock()


def _demo_token_key(token):
    return hashlib.sha256(token.encode("utf-8")).digest()


def _purge_demo_revocations(now):
    expired = [key for key, expiry in _demo_revocations.items() if expiry <= now]
    for key in expired:
        del _demo_revocations[key]


def _demo_token_revoked(token):
    with _demo_revocations_lock:
        _purge_demo_revocations(time.time())
        return _demo_token_key(token) in _demo_revocations


@app.post("/logout")
def sign_out(user=Depends(identity)):
    owner, token = user
    if LOCAL:
        try:
            claims = jwt.decode(
                token, SECRET, algorithms=["HS256"], audience="local-demo",
                options={"require": ["exp", "sub"]},
            )
            expiry = int(claims["exp"])
        except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
            raise HTTPException(401, "Session expired or invalid.")
        with _demo_revocations_lock:
            _purge_demo_revocations(time.time())
            _demo_revocations[_demo_token_key(token)] = expiry
        return {"signed_out": True}

    # identity() already verified this same token with Supabase Auth.
    # Read the session ID only to prevent an unintended global logout.
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
        session_id = UUID(claims["session_id"])
        if not session_id.int or claims.get("sub") != owner:
            raise ValueError("Invalid session")
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(401, "Session expired or invalid.")

    # Logout returns 204 with no JSON body, unlike the normal cloud() helper.
    try:
        response = httpx.request(
            "POST",
            BASE + "/auth/v1/logout?scope=local",
            headers={"apikey": KEY, "Authorization": f"Bearer {token}"},
            timeout=10,
        )
    except httpx.RequestError:
        raise HTTPException(503, "Identity service unavailable.")
    if response.status_code == 204:
        return {"signed_out": True}
    if response.status_code in (400, 401, 403):
        raise HTTPException(401, "Session expired or invalid.")
    if response.status_code == 429:
        raise HTTPException(429, "Too many attempts. Try again later.")
    raise HTTPException(502, "Identity service logout failed.")

def encode_sqlite_record(record):
    result = dict(record)

    for field in (
        "jd_requirements",
        "competency_framework",
        "screening_questionnaire",
    ):
        if result.get(field) is not None:
            result[field] = json.dumps(
                result[field],
                ensure_ascii=False,
            )

    return result


def decode_sqlite_record(record):
    result = dict(record)

    for field in (
        "jd_requirements",
        "competency_framework",
        "screening_questionnaire",
    ):
        if result.get(field) is not None:
            result[field] = json.loads(
                result[field]
            )

    return result


def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def rows(table, user, filters, columns, order=None):
    owner, token = user
    match = {**filters, "owner_id": owner}
    if not LOCAL:
        params = {key:"eq."+val for key,val in match.items()}
        params["select"] = columns
        if order:
            params["order"] = order
        return cloud("GET", "/rest/v1/"+table, token, params=params)
    # Table, column, and ordering names come only from fixed route definitions.
    where = " AND ".join(key+"=?" for key in match)
    query = f"SELECT {columns} FROM {table} WHERE {where}"
    if order:
        query += " ORDER BY "+order
    with closing(connect()) as db:
        return [
            decode_sqlite_record(row)
            for row in db.execute(
                query, list(match.values())
            )
        ]


def insert(table, user, fields):
    owner, token = user

    record = {
        **fields,
        "id": str(uuid4()),
        "owner_id": owner,
    }

    if not LOCAL:
        created = cloud(
            "POST",
            "/rest/v1/" + table,
            token,
            json=record,
        )

        if (
            not isinstance(created, list)
            or not created
            or not isinstance(created[0], dict)
        ):
            raise HTTPException(
                502,
                "Upstream did not return the created record.",
            )

        return created[0]

    stored_record = encode_sqlite_record(record)

    with closing(connect()) as db:
        try:
            with db:
                db.execute(
                    f"INSERT INTO {table} "
                    f"({','.join(stored_record)}) "
                    f"VALUES ({','.join('?' for _ in stored_record)})",
                    tuple(stored_record.values()),
                )

        except sqlite3.IntegrityError:
            raise HTTPException(
                409,
                "The record conflicts with an existing entry.",
            )
    if table == "talent_roles":
        record.update({
            "competency_approved_at": None,
            "competency_approved_by": None,
            "competency_revision": 0,
            "screening_questionnaire": None,
            "screening_competency_revision": None,
            "screening_revision": 0,
            "screening_approved_at": None,
            "screening_approved_by": None,
        })

    return record



def client_access(client_id, user):
    if not rows("talent_clients", user, {"id":str(client_id)}, "id"):
        raise HTTPException(404, "Client unavailable.")


def _setup_response(value, user, expected=None):
    owner, _ = user
    try:
        if not isinstance(value, dict) or set(value) != {"setup"}:
            raise ValueError("Invalid setup response.")
        if value["setup"] is None:
            if expected is not None:
                raise ValueError("Unconfirmed setup.")
            return {"setup": None}
        record = SetupRecord.model_validate(value["setup"])
        if str(record.owner_id) != str(UUID(str(owner))):
            raise ValueError("Invalid setup owner.")
        if expected is not None and (record.display_name != expected.display_name or record.workspace_name != expected.workspace_name
                                     or record.selected_client_id != expected.selected_client_id or record.selected_client_unavailable):
            raise ValueError("Unconfirmed setup.")
    except (ValidationError, ValueError, TypeError) as exc:
        raise HTTPException(502, "Recruiter setup could not be confirmed.") from exc
    if record.selected_client_id is not None:
        try:
            client_access(record.selected_client_id, user)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(502, "Recruiter setup could not be confirmed.") from None
            raise
    return {"setup": record.model_dump(mode="json")}


def _local_setup(user, data=None):
    owner = str(UUID(str(user[0])))
    with closing(connect()) as db:
        if data is None:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='talent_recruiter_setup'").fetchone()
            if not exists:
                return {"setup": None}
            record = db.execute("SELECT id,owner_id,display_name,workspace_name,selected_client_id,revision FROM talent_recruiter_setup WHERE owner_id=?", (owner,)).fetchone()
            if record is None:
                return {"setup": None}
            result = dict(record)
            result["selected_client_unavailable"] = False
            if result["selected_client_id"] and not db.execute("SELECT 1 FROM talent_clients WHERE id=? AND owner_id=?", (result["selected_client_id"], owner)).fetchone():
                result["selected_client_id"] = None
                result["selected_client_unavailable"] = True
            return {"setup": result}
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS talent_recruiter_setup (owner_id TEXT PRIMARY KEY, id TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL, workspace_name TEXT, selected_client_id TEXT, revision INTEGER NOT NULL)")
            selected = str(data.selected_client_id) if data.selected_client_id else None
            if selected and not db.execute("SELECT 1 FROM talent_clients WHERE id=? AND owner_id=?", (selected, owner)).fetchone():
                raise HTTPException(404, "Client unavailable.")
            record = db.execute("SELECT id,owner_id,display_name,workspace_name,selected_client_id,revision FROM talent_recruiter_setup WHERE owner_id=?", (owner,)).fetchone()
            if record is None:
                if data.expected_revision != 0:
                    raise HTTPException(409, "Recruiter setup changed; reload.")
                db.execute("INSERT INTO talent_recruiter_setup VALUES (?,?,?,?,?,1)", (owner, str(uuid4()), data.display_name, data.workspace_name, selected))
            elif (record["display_name"], record["workspace_name"], record["selected_client_id"]) != (data.display_name, data.workspace_name, selected):
                if record["revision"] != data.expected_revision or record["revision"] >= 2147483647:
                    raise HTTPException(409, "Recruiter setup changed; reload.")
                db.execute("UPDATE talent_recruiter_setup SET display_name=?,workspace_name=?,selected_client_id=?,revision=revision+1 WHERE owner_id=?", (data.display_name,data.workspace_name,selected,owner))
            record = db.execute("SELECT id,owner_id,display_name,workspace_name,selected_client_id,revision FROM talent_recruiter_setup WHERE owner_id=?", (owner,)).fetchone()
            return {"setup": {**dict(record), "selected_client_unavailable": False}}


@app.get("/recruiter/setup")
def get_recruiter_setup(response: Response, user=Depends(identity)):
    raw = _local_setup(user) if LOCAL else cloud("POST", "/rest/v1/rpc/get_recruiter_setup", user[1], json={})
    response.headers["Cache-Control"] = "no-store"
    return _setup_response(raw, user)


@app.put("/recruiter/setup")
def put_recruiter_setup(data: SetupInput, response: Response, user=Depends(identity)):
    if LOCAL:
        raw = _local_setup(user, data)
    else:
        raw = cloud("POST", "/rest/v1/rpc/put_recruiter_setup", user[1], json={
            "p_display_name": data.display_name, "p_workspace_name": data.workspace_name,
            "p_selected_client_id": str(data.selected_client_id) if data.selected_client_id else None,
            "p_expected_revision": data.expected_revision,
        })
    response.headers["Cache-Control"] = "no-store"
    return _setup_response(raw, user, expected=data)


@app.get("/clients")
def clients(user=Depends(identity)):
    return rows("talent_clients", user, {}, "id,name", "name")


@app.post("/clients", status_code=201)
def create_client(data: Client, user=Depends(identity)):
    return insert("talent_clients", user, data.model_dump())


@app.get("/clients/{client_id}/jobs")
def jobs(client_id: UUID, user=Depends(identity)):
    client_access(client_id, user)
    return rows(
        "talent_roles",
        user,
        {"client_id": str(client_id)},
        "id,client_id,owner_id,title,location,status,"
        "job_description,jd_requirements,competency_framework,hiring_manager_notes,"
        "competency_approved_at,competency_approved_by,"
        "competency_revision,"
        "screening_questionnaire,screening_competency_revision,"
"screening_revision,screening_approved_at,screening_approved_by,"
        "department,hiring_manager_name,hiring_manager_email,"
        "seniority_tier,salary_min,salary_max,"
        "salary_currency,salary_period,"
        "employment_type,notice_period_days,"
        "target_start_date,number_of_openings",
        "title"
    )
@app.post("/clients/{client_id}/jobs", status_code=201)
def create_job(client_id: UUID, data: Role, user=Depends(identity)):
    client_access(client_id, user)
    return insert("talent_roles", user, {"client_id":str(client_id),"status":"Draft", **data.model_dump(mode="json")})

@app.patch("/clients/{client_id}/jobs/{job_id}")
def update_job(
    client_id: UUID,
    job_id: UUID,
    data: dict,
    user=Depends(identity),
):
    allowed = {
        "title",
        "location",
        "job_description",
        "jd_requirements",
        "competency_framework",
        "hiring_manager_notes",
        "department",
        "hiring_manager_name",
        "hiring_manager_email",
        "seniority_tier",
        "salary_min",
        "salary_max",
        "salary_currency",
        "salary_period",
        "employment_type",
        "notice_period_days",
        "target_start_date",
        "number_of_openings",
    }

    if not data or set(data) - allowed:
        raise HTTPException(
            422, "Provide valid editable requisition fields."
        )

    client_access(client_id, user)

    owner, token = user

    filters = {
        "id": str(job_id),
        "client_id": str(client_id),
    }

    found = rows("talent_roles", user, filters, "*")

    if not isinstance(found, list):
        raise HTTPException(502, "Invalid requisition response.")

    if not found:
        raise HTTPException(404, "Requisition unavailable.")

    current = found[0]

    if not isinstance(current, dict):
        raise HTTPException(502, "Invalid requisition response.")

    if current.get("status") != "Draft":
        raise HTTPException(
            409, "Only draft requisitions can be edited."
        )

    merged = {
        key: current.get(key) for key in allowed
    }
    merged.update(data)

    try:
        validated = Role.model_validate(merged).model_dump(
            mode="json"
        )
    except ValidationError as exc:
        raise HTTPException(
            422, exc.errors()[0]["msg"]
        ) from exc

    changes = {
        key: validated[key] for key in data
    }

    match = {
        "owner_id": owner,
        **filters,
        "status": "Draft",
    }

    if not LOCAL:
        params = {
            key: "eq." + value
            for key, value in match.items()
        }

        updated = cloud(
            "PATCH",
            "/rest/v1/talent_roles",
            token,
            params=params,
            json=changes,
        )

        if not isinstance(updated, list):
            raise HTTPException(502, "Invalid update response.")

        if not updated:
            raise HTTPException(404, "Draft requisition unavailable.")

        if not isinstance(updated[0], dict):
            raise HTTPException(502, "Invalid update response.")

        return updated[0]

    stored_changes = encode_sqlite_record(changes)
    approval_sensitive_fields = {
        "title",
        "location",
        "department",
        "seniority_tier",
        "employment_type",
        "job_description",
        "hiring_manager_notes",
        "jd_requirements",
        "competency_framework",
    }

    where = " AND ".join(
        f"{key}=?" for key in match
    )

    with closing(connect()) as db:
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                locked_row = db.execute(
                    f"SELECT * FROM talent_roles WHERE {where}",
                    list(match.values()),
                ).fetchone()

                if locked_row is None:
                    raise HTTPException(
                        404, "Draft requisition unavailable."
                    )

                locked_current = decode_sqlite_record(locked_row)

                merged = {
                    key: locked_current.get(key)
                    for key in allowed
                }

                merged.update(data)

                try:
                    validated = Role.model_validate(
                        merged
                    ).model_dump(mode="json")

                except ValidationError as exc:
                    raise HTTPException(
                        422, "Invalid requisition details."
                    ) from exc

                local_changes = {
                    key: validated[key]
                    for key in data
                }

                relevant_change = any(
                    key in approval_sensitive_fields
                    and value != locked_current.get(key)
                    for key, value in local_changes.items()
                )

                if relevant_change:
                    local_changes.update({
                        "competency_revision":
                            locked_current["competency_revision"] + 1,
                        "competency_approved_at": None,
                        "competency_approved_by": None,
                        "screening_approved_at": None,
                        "screening_approved_by": None,
                    })

                stored_changes = encode_sqlite_record(
                    local_changes
                )

                assignments = ", ".join(
                    f"{key}=?" for key in stored_changes
                )

                updated = db.execute(
                    f"UPDATE talent_roles SET {assignments} "
                    f"WHERE {where} RETURNING *",
                    [*stored_changes.values(), *match.values()],
                ).fetchall()

        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                409,
                "The update conflicts with an existing record."
            ) from exc

    if not updated:
        raise HTTPException(
            404, "Draft requisition unavailable."
        )

    return decode_sqlite_record(updated[0])

    return decode_sqlite_record(updated[0])
def approve_local_competency_framework(
    client_id: UUID,
    job_id: UUID,
    owner: str,
    expected_revision: int,
):
    with closing(connect()) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")

            row = db.execute(
                """
                SELECT *
                FROM talent_roles
                WHERE id = ?
                AND client_id = ?
                AND owner_id = ?
                """,
                (str(job_id), str(client_id), owner),
            ).fetchone()

            if row is None:
                raise HTTPException(
                    404, "Requisition unavailable."
                )

            record = decode_sqlite_record(row)

            if record["status"] != "Draft":
                raise HTTPException(
                    409,
                    "Only draft requisitions can be approved."
                )

            if record["competency_revision"] != expected_revision:
                raise HTTPException(
                    409,
                    "Framework changed. Review it again."
                )

            try:
                CompetencyFramework.model_validate(
                    record.get("competency_framework")
                )

            except ValidationError as exc:
                raise HTTPException(
                    409,
                    "A valid competency framework is required."
                ) from exc

            if record["competency_approved_at"] is not None:
                return record

            approved_at = datetime.now(
                timezone.utc
            ).isoformat()

            updated = db.execute(
                """
                UPDATE talent_roles
                SET competency_approved_at = ?,
                    competency_approved_by = ?,
                    screening_approved_at = NULL,
                    screening_approved_by = NULL
                WHERE id = ?
                AND client_id = ?
                AND owner_id = ?
                AND status = 'Draft'
                AND competency_revision = ?
                RETURNING *
                """,
                (
                    approved_at,
                    owner,
                    str(job_id),
                    str(client_id),
                    owner,
                    expected_revision,
                ),
            ).fetchone()

            if updated is None:
                raise HTTPException(
                    409,
                    "Framework changed. Review it again."
                )

            return decode_sqlite_record(updated)

@app.post(
    "/clients/{client_id}/jobs/{job_id}/competencies/approve"
)
def approve_job_competencies(
    client_id: UUID,
    job_id: UUID,
    data: CompetencyApprovalInput,
    user=Depends(identity),
):
    client_access(client_id, user)

    owner, token = user

    if LOCAL:
        return approve_local_competency_framework(
            client_id,
            job_id,
            owner,
            data.expected_revision,
        )

    approved = cloud(
        "POST",
        "/rest/v1/rpc/approve_competency_framework",
        token,
        json={
            "p_client_id": str(client_id),
            "p_job_id": str(job_id),
            "p_expected_revision": data.expected_revision,
        },
    )

    if (
        not isinstance(approved, list)
        or len(approved) != 1
        or not isinstance(approved[0], dict)
    ):
        raise HTTPException(
            502,
            "Upstream did not return an approved requisition.",
        )

    record = approved[0]

    if (
        record.get("id") != str(job_id)
        or record.get("client_id") != str(client_id)
        or record.get("owner_id") != owner
        or record.get("status") != "Draft"
        or type(record.get("competency_revision")) is not int
        or record["competency_revision"] != data.expected_revision
        or record.get("competency_approved_by") != owner
        or not isinstance(
            record.get("competency_approved_at"), str
        )
        or not record["competency_approved_at"]
    ):
        raise HTTPException(
            502,
            "Upstream returned invalid approval metadata.",
        )

    try:
        CompetencyFramework.model_validate(
            record.get("competency_framework")
        )
    except ValidationError as exc:
        raise HTTPException(
            502,
            "Upstream returned an invalid competency framework.",
        ) from exc

    return record

# Include multipart framing in the request cap, separate from the file cap.
MAX_JD_REQUEST_BYTES = MAX_FILE_SIZE + 1024 * 1024


async def read_bounded_jd_upload(request: Request):
    from python_multipart.exceptions import MultipartParseError
    from starlette.datastructures import UploadFile as ParsedUploadFile
    from starlette.requests import ClientDisconnect

    lengths = request.headers.getlist("content-length")
    if len(lengths) > 1:
        raise HTTPException(400, "Invalid request length.")
    raw_length = lengths[0] if lengths else ""
    if not raw_length.isascii() or not raw_length.isdecimal():
        raise HTTPException(411, "Request length is required.")

    # Avoid converting an arbitrarily long decimal string to an integer.
    digits = raw_length.lstrip("0") or "0"
    if len(digits) > len(str(MAX_JD_REQUEST_BYTES)):
        raise HTTPException(413, "Job description upload is too large.")
    declared_length = int(digits)
    if declared_length > MAX_JD_REQUEST_BYTES:
        raise HTTPException(413, "Job description upload is too large.")
    # Preserve the existing missing-file response for an empty POST.
    if declared_length == 0:
        raise HTTPException(422, "A job description file is required.")

    media_type = request.headers.get("content-type", "").split(";", 1)[0]
    if media_type.strip().lower() != "multipart/form-data":
        raise HTTPException(415, "Multipart form data is required.")

    # Bytearray keeps overhead bounded even if an ASGI server delivers many
    # small chunks. Check the next size before retaining any chunk.
    body = bytearray()
    try:
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_JD_REQUEST_BYTES:
                raise HTTPException(413, "Job description upload is too large.")
            body.extend(chunk)
    except ClientDisconnect as exc:
        raise HTTPException(400, "Incomplete upload.") from exc

    if len(body) != declared_length:
        raise HTTPException(400, "Invalid request length.")

    payload = bytes(body)
    body.clear()

    async def receive_body():
        nonlocal payload
        content, payload = payload, b""
        return {"type": "http.request", "body": content, "more_body": False}

    # Only a validated, size-bounded request can reach the multipart parser.
    bounded_request = Request(request.scope, receive_body)
    try:
        async with bounded_request.form(
            max_files=1, max_fields=0, max_part_size=512 * 1024,
        ) as form:
            parts = form.multi_items()
            if (
                len(parts) != 1
                or parts[0][0] != "file"
                or not isinstance(parts[0][1], ParsedUploadFile)
            ):
                raise HTTPException(422, "Exactly one job description file is required.")
            file = parts[0][1]
            data = await file.read(MAX_FILE_SIZE + 1)
            if len(data) > MAX_FILE_SIZE:
                raise HTTPException(413, "File must not exceed 5 MB.")
            return file.filename or "", data
    except MultipartParseError as exc:
        raise HTTPException(400, "Invalid multipart upload.") from exc


@app.post(
    "/clients/{client_id}/jd-text",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                        "additionalProperties": False,
                    }
                }
            },
        }
    },
)
async def upload_jd(
    client_id: UUID,
    request: Request,
    user=Depends(identity),
):
    # No File(...) parameter: FastAPI must not parse the upload before auth.
    # The existing sync ownership check and extraction remain in the threadpool.
    await run_in_threadpool(client_access, client_id, user)
    filename, data = await read_bounded_jd_upload(request)
    try:
        text = await run_in_threadpool(extract_jd, filename, data)
        return {"text": text}
    except JDParseError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

@app.post(
    "/clients/{client_id}/jd-requirements",
    response_model=JDRequirements,
)
def generate_jd_requirements(
    client_id: UUID,
    data: JDExtractionInput,
    user=Depends(identity),
):
    client_access(client_id, user)

    if os.getenv("JD_AI_ENABLED") != "true":
        raise HTTPException(
            503,
            "AI requirement extraction is not enabled.",
        )

    enforce_ai_generation_rate_limit(user, "jd")

    try:
        return extract_requirements(data.job_description)

    except JDExtractionError as exc:
        raise HTTPException(
            503,
            "AI extraction unavailable. Please try again later.",
        ) from exc

@app.post(
    "/clients/{client_id}/competencies",
    response_model=CompetencyFramework,
)
def generate_job_competencies(
    client_id: UUID,
    data: CompetencyGenerationInput,
    user=Depends(identity),
):
    client_access(client_id, user)

    if os.getenv("COMPETENCY_AI_ENABLED") != "true":
        raise HTTPException(
            503,
            "AI competency generation is currently unavailable.",
        )

    enforce_ai_generation_rate_limit(user, "competencies")

    try:
        return generate_competencies(data)

    except CompetencyGenerationError as exc:
        raise HTTPException(
            503,
            "Unable to generate competencies. Please try again.",
        ) from exc

class ScreeningGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )


class ScreeningGenerationResponse(BaseModel):
    competency_revision: int
    questionnaire: ScreeningQuestionnaire

def screening_generation_snapshot(
    client_id: UUID,
    job_id: UUID,
    user,
    expected_revision: int,
):
    owner, _ = user

    records = rows(
        "talent_roles",
        user,
        {
            "client_id": str(client_id),
            "id": str(job_id),
        },
        "id,client_id,owner_id,status,title,"
        "job_description,hiring_manager_notes,"
        "jd_requirements,competency_framework,"
        "competency_approved_at,"
        "competency_approved_by,"
        "competency_revision",
    )

    if not isinstance(records, list):
        raise HTTPException(
            502,
            "Invalid requisition response.",
        )

    if not records:
        raise HTTPException(
            404,
            "Requisition unavailable.",
        )

    if len(records) != 1 or not isinstance(records[0], dict):
        raise HTTPException(
            502,
            "Invalid requisition response.",
        )

    record = records[0]

    if (
        record.get("id") != str(job_id)
        or record.get("client_id") != str(client_id)
        or record.get("owner_id") != owner
    ):
        raise HTTPException(
            404,
            "Requisition unavailable.",
        )

    if record.get("status") != "Draft":
        raise HTTPException(
            409,
            "Only draft requisitions can generate screening questions.",
        )

    revision = record.get("competency_revision")

    if (
        type(revision) is not int
        or revision != expected_revision
    ):
        raise HTTPException(
            409,
            "Framework changed. Review it again.",
        )

    approved_at = record.get("competency_approved_at")

    if (
        not isinstance(approved_at, str)
        or not approved_at.strip()
        or record.get("competency_approved_by") != owner
    ):
        raise HTTPException(
            409,
            "Approve the competency framework first.",
        )

    try:
        generation_data = ScreeningGenerationInput(
            title=record.get("title"),
            job_description=record.get("job_description"),
            hiring_manager_notes=record.get("hiring_manager_notes"),
            jd_requirements=record.get("jd_requirements"),
            competency_framework=record.get("competency_framework"),
        )

    except ValidationError as exc:
        raise HTTPException(
            409,
            "A valid saved job description and competency framework are required.",
        ) from exc

    return generation_data, approved_at

@app.post(
    "/clients/{client_id}/jobs/{job_id}/screening-questionnaire/generate",
    response_model=ScreeningGenerationResponse,
)
def generate_job_screening_questionnaire(
    client_id: UUID,
    job_id: UUID,
    data: ScreeningGenerationRequest,
    user=Depends(identity),
):
    client_access(client_id, user)

    generation_data, approved_at = (
        screening_generation_snapshot(
            client_id,
            job_id,
            user,
            data.expected_revision,
        )
    )

    if os.getenv("SCREENING_AI_ENABLED") != "true":
        raise HTTPException(
            503,
            "AI screening generation is currently unavailable.",
        )

    enforce_ai_generation_rate_limit(user, "screening")

    try:
        questionnaire = generate_screening_questionnaire(
            generation_data
        )

    except ScreeningGenerationError as exc:
        raise HTTPException(
            503,
            "Unable to generate screening questions. Please try again.",
        ) from exc

    current_data, current_approved_at = (
        screening_generation_snapshot(
            client_id,
            job_id,
            user,
            data.expected_revision,
        )
    )

    if (
        current_data != generation_data
        or current_approved_at != approved_at
    ):
        raise HTTPException(
            409,
            "Requisition changed during generation. Review it again.",
        )

    return ScreeningGenerationResponse(
        competency_revision=data.expected_revision,
        questionnaire=questionnaire,
    )

class ScreeningSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_competency_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )

    expected_screening_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )

    questionnaire: ScreeningQuestionnaire
def save_local_screening_questionnaire(
    client_id: UUID,
    job_id: UUID,
    owner: str,
    data: ScreeningSaveRequest,
):
    with closing(connect()) as db:
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                row = db.execute(
                    """
                    SELECT *
                    FROM talent_roles
                    WHERE id = ?
                    AND client_id = ?
                    AND owner_id = ?
                    """,
                    (str(job_id), str(client_id), owner),
                ).fetchone()

                if row is None:
                    raise HTTPException(
                        404,
                        "Requisition unavailable.",
                    )

                record = decode_sqlite_record(row)

                if record["status"] != "Draft":
                    raise HTTPException(
                        409,
                        "Only draft requisitions can be edited.",
                    )

                if (
                    record["competency_revision"]
                    != data.expected_competency_revision
                ):
                    raise HTTPException(
                        409,
                        "Competency framework changed.",
                    )

                if (
                    record["screening_revision"]
                    != data.expected_screening_revision
                ):
                    raise HTTPException(
                        409,
                        "Screening questionnaire changed.",
                    )

                if (
                    not record.get("competency_approved_at")
                    or record.get("competency_approved_by") != owner
                ):
                    raise HTTPException(
                        409,
                        "Approve the competency framework first.",
                    )

                try:
                    framework = CompetencyFramework.model_validate(
                        record.get("competency_framework")
                    )

                except ValidationError as exc:
                    raise HTTPException(
                        409,
                        "A valid competency framework is required.",
                    ) from exc

                try:
                    validate_questionnaire_for_framework(
                        data.questionnaire,
                        framework,
                    )

                except ValueError as exc:
                    raise HTTPException(
                        422,
                        "Questions must match all approved competencies.",
                    ) from exc

                questionnaire = data.questionnaire.model_dump(
                    mode="json"
                )

                if (
                    record.get("screening_questionnaire")
                    == questionnaire

                    and record.get("screening_competency_revision")
                    == data.expected_competency_revision
                ):
                    return record

                if record["screening_revision"] >= 2147483647:
                    raise HTTPException(
                        409,
                        "Screening revision limit reached.",
                    )

                updated = db.execute(
                    """
                    UPDATE talent_roles
                    SET screening_questionnaire = ?,
                        screening_competency_revision = ?,
                        screening_revision = screening_revision + 1,
                        screening_approved_at = NULL,
                        screening_approved_by = NULL
                    WHERE id = ?
                    AND client_id = ?
                    AND owner_id = ?
                    AND status = 'Draft'
                    AND competency_revision = ?
                    AND screening_revision = ?
                    RETURNING *
                    """,
                    (
                        json.dumps(
                            questionnaire,
                            ensure_ascii=False,
                        ),
                        data.expected_competency_revision,
                        str(job_id),
                        str(client_id),
                        owner,
                        data.expected_competency_revision,
                        data.expected_screening_revision,
                    ),
                ).fetchone()

                if updated is None:
                    raise HTTPException(
                        409,
                        "Screening questionnaire changed.",
                    )

                return decode_sqlite_record(updated)

        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                409,
                "The questionnaire could not be saved.",
            ) from exc

        except sqlite3.OperationalError as exc:
            raise HTTPException(
                503,
                "Local database unavailable.",
            ) from exc

@app.post(
    "/clients/{client_id}/jobs/{job_id}/screening-questionnaire/save"
)
def save_job_screening_questionnaire(
    client_id: UUID,
    job_id: UUID,
    data: ScreeningSaveRequest,
    user=Depends(identity),
):
    client_access(client_id, user)

    owner, token = user

    if LOCAL:
        return save_local_screening_questionnaire(
            client_id,
            job_id,
            owner,
            data,
        )

    questionnaire = data.questionnaire.model_dump(
        mode="json"
    )

    saved = cloud(
        "POST",
        "/rest/v1/rpc/save_screening_questionnaire",
        token,
        json={
            "p_client_id": str(client_id),
            "p_job_id": str(job_id),
            "p_expected_competency_revision":
                data.expected_competency_revision,
            "p_expected_screening_revision":
                data.expected_screening_revision,
            "p_questionnaire": questionnaire,
        },
    )

    if (
        not isinstance(saved, list)
        or len(saved) != 1
        or not isinstance(saved[0], dict)
    ):
        raise HTTPException(
            502,
            "Upstream did not return the saved questionnaire.",
        )

    record = saved[0]

    revision = record.get("screening_revision")

    if (
        record.get("id") != str(job_id)
        or record.get("client_id") != str(client_id)
        or record.get("owner_id") != owner
        or record.get("status") != "Draft"
        or type(record.get("competency_revision")) is not int
        or record["competency_revision"]
            != data.expected_competency_revision
        or type(record.get("screening_competency_revision")) is not int
        or record["screening_competency_revision"]
            != data.expected_competency_revision
        or type(revision) is not int
        or revision <= 0
        or revision not in (
            data.expected_screening_revision,
            data.expected_screening_revision + 1,
        )
        or record.get("screening_questionnaire") != questionnaire
        or record.get("competency_approved_by") != owner
        or not isinstance(
            record.get("competency_approved_at"), str
        )
        or not record["competency_approved_at"]
        or "screening_approved_at" not in record
        or "screening_approved_by" not in record
    ):
        raise HTTPException(
            502,
            "Upstream returned invalid screening metadata.",
        )

    approved_at = record["screening_approved_at"]
    approved_by = record["screening_approved_by"]

    if (
        (approved_at is None and approved_by is not None)
        or (
            approved_at is not None
            and (
                not isinstance(approved_at, str)
                or not approved_at
                or approved_by != owner
            )
        )
        or (
            revision > data.expected_screening_revision
            and approved_at is not None
        )
    ):
        raise HTTPException(
            502,
            "Upstream returned invalid screening approval.",
        )

    return record

class ScreeningTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_competency_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )

    expected_screening_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )


def valid_approval_timestamp(value):
    from datetime import datetime

    if not isinstance(value, str) or not value:
        return False

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        return (
            parsed.tzinfo is not None
            and parsed.utcoffset() is not None
        )

    except (ValueError, OverflowError):
        return False


def require_current_screening_record(record, owner):
    if (
        not valid_approval_timestamp(
            record.get("competency_approved_at")
        )
        or record.get("competency_approved_by") != owner
    ):
        raise HTTPException(
            409,
            "Approve the competency framework first.",
        )

    try:
        framework = CompetencyFramework.model_validate(
            record.get("competency_framework")
        )

    except ValidationError as exc:
        raise HTTPException(
            409,
            "Approve the competency framework first.",
        ) from exc

    revision = record.get("screening_revision")
    source = record.get("screening_competency_revision")

    if (
        type(revision) is not int
        or revision <= 0
        or type(source) is not int
        or source != record.get("competency_revision")
        or record.get("screening_questionnaire") is None
    ):
        raise HTTPException(
            409,
            "Save a current screening questionnaire first.",
        )

    try:
        questionnaire = ScreeningQuestionnaire.model_validate(
            record.get("screening_questionnaire")
        )

        validate_questionnaire_for_framework(
            questionnaire,
            framework,
        )

    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            409,
            "Screening questionnaire requires review.",
        ) from exc


def is_screening_approved_record(record, owner):
    return (
        valid_approval_timestamp(
            record.get("screening_approved_at")
        )
        and record.get("screening_approved_by") == owner
    )


def transition_local_screening(
    client_id: UUID,
    job_id: UUID,
    owner: str,
    data: ScreeningTransitionRequest,
    activate: bool,
):
    from datetime import datetime, timezone

    with closing(connect()) as db:
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")

                row = db.execute(
                    """
                    SELECT *
                    FROM talent_roles
                    WHERE id = ?
                    AND client_id = ?
                    AND owner_id = ?
                    """,
                    (
                        str(job_id),
                        str(client_id),
                        owner,
                    ),
                ).fetchone()

                if row is None:
                    raise HTTPException(
                        404,
                        "Requisition unavailable.",
                    )

                record = decode_sqlite_record(row)

                if not activate and record["status"] != "Draft":
                    raise HTTPException(
                        409,
                        "Only draft requisitions can be edited.",
                    )

                if (
                    record["competency_revision"]
                    != data.expected_competency_revision
                ):
                    raise HTTPException(
                        409,
                        "Competency framework changed.",
                    )

                if (
                    record["screening_revision"]
                    != data.expected_screening_revision
                ):
                    raise HTTPException(
                        409,
                        "Screening questionnaire changed.",
                    )

                require_current_screening_record(
                    record,
                    owner,
                )

                approved = is_screening_approved_record(
                    record,
                    owner,
                )

                if activate:
                    if not approved:
                        raise HTTPException(
                            409,
                            "Approve the screening questionnaire first.",
                        )

                    if record["status"] == "Active":
                        return record

                    if record["status"] != "Draft":
                        raise HTTPException(
                            409,
                            "Only draft requisitions can be activated.",
                        )

                    assignments = "status = 'Active'"
                    parameters = ()

                else:
                    if approved:
                        return record

                    assignments = (
                        "screening_approved_at = ?, "
                        "screening_approved_by = ?"
                    )

                    parameters = (
                        datetime.now(timezone.utc).isoformat(),
                        owner,
                    )

                updated = db.execute(
                    "UPDATE talent_roles SET " + assignments +
                    """
                    WHERE id = ?
                    AND client_id = ?
                    AND owner_id = ?
                    AND status = 'Draft'
                    AND competency_revision = ?
                    AND screening_revision = ?
                    RETURNING *
                    """,
                    parameters + (
                        str(job_id),
                        str(client_id),
                        owner,
                        data.expected_competency_revision,
                        data.expected_screening_revision,
                    ),
                ).fetchone()

                if updated is None:
                    raise HTTPException(
                        409,
                        "Requisition changed. Review it again.",
                    )

                return decode_sqlite_record(updated)

        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                409,
                "Requisition transition could not be completed.",
            ) from exc

        except sqlite3.OperationalError as exc:
            raise HTTPException(
                503,
                "Local database unavailable.",
            ) from exc


def transition_job_screening(
    client_id: UUID,
    job_id: UUID,
    data: ScreeningTransitionRequest,
    user,
    activate: bool,
):
    client_access(client_id, user)

    owner, token = user

    if LOCAL:
        return transition_local_screening(
            client_id,
            job_id,
            owner,
            data,
            activate,
        )

    rpc = (
        "activate_requisition"
        if activate
        else "approve_screening_questionnaire"
    )

    result = cloud(
        "POST",
        "/rest/v1/rpc/" + rpc,
        token,
        json={
            "p_client_id": str(client_id),
            "p_job_id": str(job_id),
            "p_expected_competency_revision":
                data.expected_competency_revision,
            "p_expected_screening_revision":
                data.expected_screening_revision,
        },
    )

    if (
        not isinstance(result, list)
        or len(result) != 1
        or not isinstance(result[0], dict)
    ):
        raise HTTPException(
            502,
            "Upstream returned an invalid requisition.",
        )

    record = result[0]

    expected_status = "Active" if activate else "Draft"

    if (
        record.get("id") != str(job_id)
        or record.get("client_id") != str(client_id)
        or record.get("owner_id") != owner
        or record.get("status") != expected_status
        or type(record.get("competency_revision")) is not int
        or record["competency_revision"]
            != data.expected_competency_revision
        or type(record.get("screening_revision")) is not int
        or record["screening_revision"]
            != data.expected_screening_revision
        or not is_screening_approved_record(record, owner)
    ):
        raise HTTPException(
            502,
            "Upstream returned invalid approval metadata.",
        )

    try:
        require_current_screening_record(record, owner)

    except HTTPException as exc:
        raise HTTPException(
            502,
            "Upstream returned an invalid screening questionnaire.",
        ) from exc

    return record


@app.post(
    "/clients/{client_id}/jobs/{job_id}"
    "/screening-questionnaire/approve"
)
def approve_job_screening_questionnaire(
    client_id: UUID,
    job_id: UUID,
    data: ScreeningTransitionRequest,
    user=Depends(identity),
):
    return transition_job_screening(
        client_id,
        job_id,
        data,
        user,
        activate=False,
    )


@app.post(
    "/clients/{client_id}/jobs/{job_id}/activate"
)
def activate_job_requisition(
    client_id: UUID,
    job_id: UUID,
    data: ScreeningTransitionRequest,
    user=Depends(identity),
):
    return transition_job_screening(
        client_id,
        job_id,
        data,
        user,
        activate=True,
    )


class ApplicationLinkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: UUID | None
    issued_at: str | None


class PublicScreeningQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: int = Field(
        strict=True,
        ge=1,
        le=20,
    )

    question: str = Field(
        min_length=1,
        max_length=500,
    )


class PublicRequisitionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        min_length=1,
        max_length=160,
    )

    location: str = Field(
        min_length=1,
        max_length=160,
    )

    department: str | None = None
    employment_type: str | None = None

    job_description: str | None = Field(
        default=None,
        max_length=10000,
    )

    questions: list[PublicScreeningQuestion] = Field(
        min_length=1,
        max_length=20,
    )


def require_application_link_mode():
    if LOCAL:
        raise HTTPException(
            503,
            "Application links require Supabase mode.",
        )


def validate_application_link_result(
    result,
    required=False,
):
    if not isinstance(result, list):
        raise HTTPException(
            502,
            "Invalid application link response.",
        )

    if not result and not required:
        return ApplicationLinkResponse(
            token=None,
            issued_at=None,
        )

    if len(result) != 1:
        raise HTTPException(
            502,
            "Invalid application link response.",
        )

    try:
        link = ApplicationLinkResponse.model_validate(
            result[0]
        )

    except ValidationError as exc:
        raise HTTPException(
            502,
            "Invalid application link metadata.",
        ) from exc

    if (
        link.token is None
        or not valid_approval_timestamp(link.issued_at)
    ):
        raise HTTPException(
            502,
            "Invalid application link metadata.",
        )

    return link


def application_link_action(
    client_id: UUID,
    job_id: UUID,
    user,
    action: str,
):
    require_application_link_mode()

    client_access(client_id, user)

    rpc_names = {
        "get": "get_application_link",
        "issue": "issue_application_link",
        "revoke": "revoke_application_link",
    }

    result = cloud(
        "POST",
        "/rest/v1/rpc/" + rpc_names[action],
        user[1],
        json={
            "p_client_id": str(client_id),
            "p_job_id": str(job_id),
        },
    )

    if action == "revoke":
        if result is not True:
            raise HTTPException(
                502,
                "Application link revocation failed.",
            )

        return {"revoked": True}

    return validate_application_link_result(
        result,
        required=(action == "issue"),
    )


@app.get(
    "/clients/{client_id}/jobs/{job_id}/application-link",
    response_model=ApplicationLinkResponse,
)
def read_application_link(
    client_id: UUID,
    job_id: UUID,
    user=Depends(identity),
):
    return application_link_action(
        client_id,
        job_id,
        user,
        "get",
    )


@app.post(
    "/clients/{client_id}/jobs/{job_id}/application-link",
    response_model=ApplicationLinkResponse,
)
def create_application_link(
    client_id: UUID,
    job_id: UUID,
    user=Depends(identity),
):
    return application_link_action(
        client_id,
        job_id,
        user,
        "issue",
    )


@app.post(
    "/clients/{client_id}/jobs/{job_id}/application-link/revoke"
)
def revoke_job_application_link(
    client_id: UUID,
    job_id: UUID,
    user=Depends(identity),
):
    return application_link_action(
        client_id,
        job_id,
        user,
        "revoke",
    )


@app.get(
    "/public/requisitions/{token}",
    response_model=PublicRequisitionResponse,
    dependencies=[Depends(enforce_public_requisition_read_limit)],
)
def public_requisition(
    token: UUID,
    response: Response,
):
    require_application_link_mode()

    result = cloud(
        "POST",
        "/rest/v1/rpc/get_public_requisition",
        json={
            "p_token": str(token),
        },
    )

    if not isinstance(result, list):
        raise HTTPException(
            502,
            "Invalid public requisition response.",
        )

    if not result:
        raise HTTPException(
            404,
            "Application link unavailable.",
        )

    if len(result) != 1:
        raise HTTPException(
            502,
            "Invalid public requisition response.",
        )

    try:
        requisition = PublicRequisitionResponse.model_validate(
            result[0]
        )

    except ValidationError as exc:
        raise HTTPException(
            502,
            "Invalid public requisition response.",
        ) from exc

    actual_ids = [
        item.question_id
        for item in requisition.questions
    ]

    expected_ids = list(
        range(1, len(requisition.questions) + 1)
    )

    if actual_ids != expected_ids:
        raise HTTPException(
            502,
            "Invalid screening question identifiers.",
        )

    response.headers["Cache-Control"] = "no-store"

    return requisition


@app.post(
    "/public/requisitions/{token}/applications",
    status_code=202,
)
async def submit_candidate_application(
    token: UUID,
    request: Request,
    response: Response,
):
    require_application_link_mode()

    headers = candidate_service_headers()

    enforce_public_application_submit_limit(request, token)

    requisition = await run_in_threadpool(
        public_requisition,
        token,
        response,
    )

    submission, cv_bytes = await parse_candidate_request(
        request
    )

    expected_ids = [
        question.question_id
        for question in requisition.questions
    ]

    received_ids = [
        answer.question_id
        for answer in submission.answers
    ]

    if received_ids != expected_ids:
        raise HTTPException(
            422,
            "Answer every screening question in order.",
        )

    response.headers["Cache-Control"] = "no-store"

    return await run_in_threadpool(
        upload_and_save_candidate,
        BASE,
        headers,
        token,
        submission,
        cv_bytes,
    )

class ApplicationAssessmentContextResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: UUID
    job_id: UUID

    competency_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )

    screening_revision: int = Field(
        strict=True,
        ge=1,
        le=2147483647,
    )

    competency_framework: CompetencyFramework

    screening_questionnaire: ScreeningQuestionnaire

    captured_at: AwareDatetime

class CandidateApplicantResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    job_id: UUID

    candidate_name: str = Field(
        min_length=1,
        max_length=160,
    )

    candidate_email: str = Field(
        min_length=3,
        max_length=320,
    )

    current_salary: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"), max_digits=12, decimal_places=2)
    expected_salary: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"), max_digits=12, decimal_places=2)
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    salary_period: Literal["monthly", "annual"] | None = None
    notice_period_days: int | None = Field(default=None, strict=True, ge=0, le=3650)
    mobile_number: str | None = Field(default=None, max_length=32)
    current_location: str | None = Field(default=None, max_length=160)
    linkedin_url: str | None = Field(default=None, max_length=150)
    work_status: str | None = Field(default=None, max_length=160)

    @field_validator("mobile_number", "current_location", "linkedin_url", "work_status", mode="before")
    @classmethod
    def validate_saved_contact(cls, value, info):
        if optional_candidate_contact(value, info.field_name) != value:
            raise ValueError("Invalid saved candidate detail.")
        return value

    cv_size_bytes: int = Field(
        strict=True,
        ge=1,
        le=MAX_CV_BYTES,
    )

    answers: list[CandidateAnswer] = Field(
        min_length=1,
        max_length=20,
    )

    screening_revision: int = Field(
        strict=True,
        ge=1,
    )

    status: Literal["Applied", "Screening", "Under Review", "Interview", "Shortlist", "Offer", "Hired", "Rejected"]

    submitted_at: AwareDatetime

    @model_validator(mode="after")
    def validate_salary_context(self):
        has_amount = self.current_salary is not None or self.expected_salary is not None
        has_context = self.salary_currency is not None and self.salary_period is not None
        if has_amount != has_context or (not has_amount and (self.salary_currency is not None or self.salary_period is not None)):
            raise ValueError("Invalid salary context.")
        return self


def require_owned_application_job(
    client_id,
    job_id,
    user,
):
    require_application_link_mode()

    client_access(client_id, user)

    owner, token = user

    result = cloud(
        "GET",
        "/rest/v1/talent_roles",
        token,
        params={
            "select": (
                "id,client_id,owner_id,"
                "status,screening_revision"
            ),
            "id": f"eq.{job_id}",
            "client_id": f"eq.{client_id}",
            "owner_id": f"eq.{owner}",
            "limit": "1",
        },
    )

    if result == []:
        raise HTTPException(
            404,
            "Requisition unavailable.",
        )

    if (
        not isinstance(result, list)
        or len(result) != 1
        or not isinstance(result[0], dict)
    ):
        raise HTTPException(
            502,
            "Invalid requisition response.",
        )

    role = result[0]

    if (
        role.get("id") != str(job_id)
        or role.get("client_id") != str(client_id)
        or role.get("owner_id") != str(owner)
    ):
        raise HTTPException(
            404,
            "Requisition unavailable.",
        )

    if role.get("status") != "Active":
        raise HTTPException(
            409,
            "Activate the requisition first.",
        )

    if (
        type(role.get("screening_revision")) is not int
        or role["screening_revision"] < 1
    ):
        raise HTTPException(
            502,
            "Invalid screening revision.",
        )

    return role, token


@app.get(
    "/clients/{client_id}/jobs/{job_id}/applications"
)
def list_job_applications(
    client_id: UUID,
    job_id: UUID,
    response: Response,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1000000),
    user=Depends(identity),
):
    role, token = require_owned_application_job(
        client_id,
        job_id,
        user,
    )

    result = load_applicant_page(
        cloud, CandidateApplicantResponse, client_id, job_id, token,
        role["screening_revision"], limit, offset,
    )
    response.headers["Cache-Control"] = "no-store"
    return result


CandidateStage = Literal["Applied", "Screening", "Under Review", "Interview", "Shortlist", "Offer", "Hired", "Rejected"]
ReviewReason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class CandidateStageChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_stage: CandidateStage
    new_stage: CandidateStage
    reason: ReviewReason


class CandidateScoreOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    competency_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    expected_score: int | None = Field(strict=True, ge=0, le=100)
    expected_event_id: int | None = Field(strict=True, ge=1, le=9007199254740991)
    new_score: int = Field(strict=True, ge=0, le=100)
    reason: ReviewReason


class CandidateReviewEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(strict=True, ge=1)
    action: Literal["stage", "score_override"]
    assessment_id: UUID | None
    competency_name: str | None
    previous_value: StrictStr | StrictInt | None
    updated_value: StrictStr | StrictInt
    reason: ReviewReason
    actor_id: UUID
    created_at: AwareDatetime

    @model_validator(mode="after")
    def validate_action(self):
        stages = {"Applied", "Screening", "Under Review", "Interview", "Shortlist", "Offer", "Hired", "Rejected"}
        if self.action == "stage":
            if self.assessment_id is not None or self.competency_name is not None or self.previous_value not in stages or self.updated_value not in stages:
                raise ValueError("Invalid stage event.")
        elif (self.assessment_id is None or not self.competency_name or
              type(self.updated_value) is not int or not 0 <= self.updated_value <= 100 or
              (self.previous_value is not None and (type(self.previous_value) is not int or not 0 <= self.previous_value <= 100))):
            raise ValueError("Invalid score event.")
        return self


class CandidateOverrideRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    competency_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    score: int = Field(strict=True, ge=0, le=100)
    event_id: int = Field(strict=True, ge=1)


class CandidateReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    application_id: UUID
    job_id: UUID
    stage: CandidateStage
    assessment_id: UUID | None
    overrides: list[CandidateOverrideRecord] = Field(max_length=10)
    events: list[CandidateReviewEvent] = Field(max_length=50)
    has_more: bool = Field(strict=True)
    adjusted_overall_score: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    adjusted_coverage: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)


class CandidateStageResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: CandidateStage
    event_id: int = Field(strict=True, ge=1, le=9007199254740991)


class CandidateOverrideResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    competency_name: str
    score: int = Field(strict=True, ge=0, le=100)
    event_id: int = Field(strict=True, ge=1, le=9007199254740991)


def candidate_review_rpc(name, client_id, job_id, application_id, user, extra):
    _, token = require_owned_application_job(client_id, job_id, user)
    return cloud("POST", "/rest/v1/rpc/" + name, token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id),
        "p_application_id": str(application_id), **extra,
    })


@app.get("/clients/{client_id}/jobs/{job_id}/applications/{application_id}/review")
def get_candidate_review(client_id: UUID, job_id: UUID, application_id: UUID, response: Response,
                         offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    result = candidate_review_rpc("get_candidate_review", client_id, job_id, application_id, user, {"p_offset": offset})
    try:
        # Adjusted values are calculated here from the captured assessment, never trusted from an RPC response.
        if isinstance(result, dict) and ({"adjusted_overall_score", "adjusted_coverage"} & result.keys()):
            raise ValueError("Unexpected calculated score.")
        review = CandidateReviewResponse.model_validate(result)
        if review.application_id != application_id or review.job_id != job_id:
            raise ValueError("Invalid review identifiers.")
        if (review.assessment_id is None and review.overrides) or len({o.competency_name for o in review.overrides}) != len(review.overrides):
            raise ValueError("Invalid overrides.")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(502, "Invalid candidate review response.") from exc
    if review.assessment_id is not None:
        # Use the immutable assessed snapshot and the existing deterministic
        # scoring rules. Never replace the AI result or invent missing scores.
        latest = get_latest_application_assessment(client_id, job_id, application_id, response, user)
        assessment = latest.get("assessment") if isinstance(latest, dict) else None
        if assessment is None or assessment.assessment_id != review.assessment_id:
            raise HTTPException(409, "Assessment changed. Reload the review.")
        context = get_application_assessment_context(client_id, job_id, application_id, response, user)
        scores = {item.competency_name: item.score for item in assessment.assessment_result.competencies}
        for override in review.overrides:
            if override.competency_name not in scores:
                raise HTTPException(502, "Invalid candidate review response.")
            scores[override.competency_name] = override.score
        try:
            adjusted = calculate_framework_score(context.competency_framework, scores)
        except ValueError as exc:
            raise HTTPException(502, "Invalid candidate review response.") from exc
        review.adjusted_overall_score = adjusted["score"]
        review.adjusted_coverage = adjusted["coverage"]
    response.headers["Cache-Control"] = "no-store"
    return review


@app.post("/clients/{client_id}/jobs/{job_id}/applications/{application_id}/stage")
def change_candidate_stage(client_id: UUID, job_id: UUID, application_id: UUID,
                           data: CandidateStageChange, response: Response, user=Depends(identity)):
    result = candidate_review_rpc("change_candidate_stage", client_id, job_id, application_id, user,
        {"p_expected_stage": data.expected_stage, "p_new_stage": data.new_stage, "p_reason": data.reason})
    try:
        result = CandidateStageResult.model_validate(result)
        if result.stage != data.new_stage:
            raise ValueError("Unexpected stage.")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(502, "Stage change could not be confirmed. Reload before retrying.") from exc
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/applications/{application_id}/score-override")
def override_candidate_score(client_id: UUID, job_id: UUID, application_id: UUID,
                             data: CandidateScoreOverride, response: Response, user=Depends(identity)):
    result = candidate_review_rpc("override_candidate_score", client_id, job_id, application_id, user,
        {"p_assessment_id": str(data.assessment_id), "p_competency_name": data.competency_name,
         "p_expected_score": data.expected_score, "p_expected_event_id": data.expected_event_id,
         "p_new_score": data.new_score, "p_reason": data.reason})
    try:
        result = CandidateOverrideResult.model_validate(result)
        if result.assessment_id != data.assessment_id or result.competency_name != data.competency_name or result.score != data.new_score:
            raise ValueError("Unexpected score.")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(502, "Score override could not be confirmed. Reload before retrying.") from exc
    response.headers["Cache-Control"] = "no-store"
    return result

def authorized_application_cv_source(client_id, job_id, application_id, user):
    """Read CV metadata through the signed owner/session and application RLS path."""
    _, token = require_owned_application_job(
        client_id,
        job_id,
        user,
    )

    records = cloud(
        "GET",
        "/rest/v1/talent_applications",
        token,
        params={
            "select": (
                "id,job_id,cv_object_path,"
                "cv_size_bytes"
            ),
            "id": f"eq.{application_id}",
            "job_id": f"eq.{job_id}",
            "limit": "1",
        },
    )

    if records == []:
        raise HTTPException(
            404,
            "Application unavailable.",
        )

    if (
        not isinstance(records, list)
        or len(records) != 1
        or not isinstance(records[0], dict)
    ):
        raise HTTPException(
            502,
            "Invalid application response.",
        )

    record = records[0]

    paths = {f"{application_id}/cv.pdf": ("pdf", PDF_MIME), f"{application_id}/cv.docx": ("docx", DOCX_MIME)}
    stored_path = record.get("cv_object_path")
    cv_format = paths.get(stored_path) if isinstance(stored_path, str) else None

    size = record.get("cv_size_bytes")

    if (
        record.get("id") != str(application_id)
        or record.get("job_id") != str(job_id)
        or cv_format is None
        or type(size) is not int
        or not 1 <= size <= MAX_CV_BYTES
    ):
        raise HTTPException(
            502,
            "Invalid CV metadata.",
        )

    return token, stored_path, cv_format, size


@app.get(
    "/clients/{client_id}/jobs/{job_id}/"
    "applications/{application_id}/cv"
)
def download_job_application_cv(
    client_id: UUID,
    job_id: UUID,
    application_id: UUID,
    user=Depends(identity),
):
    token, stored_path, cv_format, size = authorized_application_cv_source(client_id, job_id, application_id, user)
    headers = candidate_service_headers()

    download_args = (
        BASE,
        headers,
        application_id,
        size,
    )
    content = download_candidate_cv(*download_args) if cv_format[0] == "pdf" else download_candidate_cv(*download_args, cv_format="docx")

    # The service-credential Storage read is a separate transaction. Recheck
    # the signed owner, session, RLS and metadata after the buffered read so a
    # revocation observed during that read prevents delivery. This is not an
    # atomic revocation guarantee: access can change again after this check.
    current = authorized_application_cv_source(client_id, job_id, application_id, user)
    if current != (token, stored_path, cv_format, size):
        raise HTTPException(409, "Application CV changed. Reload before retrying.")

    return Response(
        content=content,
        media_type=cv_format[1],
        headers={
            "Content-Disposition": (
                f'attachment; filename="candidate-cv.{cv_format[0]}"'
            ),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )

@app.get(
    "/clients/{client_id}/jobs/{job_id}/"
    "applications/{application_id}/assessment-context",
    response_model=ApplicationAssessmentContextResponse,
)
def get_application_assessment_context(
    client_id: UUID,
    job_id: UUID,
    application_id: UUID,
    response: Response,
    user=Depends(identity),
):

    _, token = require_owned_application_job(
        client_id,
        job_id,
        user,
    )

    records = cloud(
        "POST",
        "/rest/v1/rpc/get_application_assessment_context",
        token,
        json={
            "p_client_id": str(client_id),
            "p_job_id": str(job_id),
            "p_application_id": str(application_id),
        },
    )

    if (
        not isinstance(records, list)
        or len(records) != 1
        or not isinstance(records[0], dict)
    ):
        raise HTTPException(
            502,
            "Invalid assessment context response.",
        )

    try:

        context = (
            ApplicationAssessmentContextResponse.model_validate(
                records[0]
            )
        )

        validate_questionnaire_for_framework(
            context.screening_questionnaire,
            context.competency_framework,
        )

    except (ValidationError, ValueError) as exc:

        raise HTTPException(
            502,
            "Invalid assessment context data.",
        ) from exc

    if (
        context.application_id != application_id
        or context.job_id != job_id
    ):
        raise HTTPException(
            502,
            "Invalid assessment context metadata.",
        )

    response.headers["Cache-Control"] = "no-store"

    return context

class LatestApplicationAssessmentResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    assessment_id: UUID
    application_id: UUID
    job_id: UUID

    competency_revision: int = Field(
        strict=True,
        ge=0,
        le=2147483647,
    )

    screening_revision: int = Field(
        strict=True,
        ge=1,
        le=2147483647,
    )

    model_id: str = Field(
        strict=True,
        min_length=1,
        max_length=120,
    )

    rubric_version: str = Field(
        strict=True,
        min_length=1,
        max_length=64,
    )

    assessment_result: CandidateAssessmentResult

    overall_score: float | None = Field(
        strict=True,
        ge=0,
        le=100,
        allow_inf_nan=False,
    )

    coverage: float = Field(
        strict=True,
        ge=0,
        le=100,
        allow_inf_nan=False,
    )

    cv_text_available: bool = Field(strict=True)

    generated_by: UUID

    generated_at: AwareDatetime

@app.get(
    "/clients/{client_id}/jobs/{job_id}/"
    "applications/{application_id}/assessment"
)
def get_latest_application_assessment(
    client_id: UUID,
    job_id: UUID,
    application_id: UUID,
    response: Response,
    user=Depends(identity),
):

    _, token = require_owned_application_job(
        client_id,
        job_id,
        user,
    )

    owner, _ = user

    records = cloud(
        "POST",
        "/rest/v1/rpc/get_latest_application_assessment",
        token,
        json={
            "p_client_id": str(client_id),
            "p_job_id": str(job_id),
            "p_application_id": str(application_id),
        },
    )

    if records == []:

        response.headers["Cache-Control"] = "no-store"

        return {"assessment": None}

    if (
        not isinstance(records, list)
        or len(records) != 1
        or not isinstance(records[0], dict)
    ):
        raise HTTPException(
            502,
            "Invalid assessment response.",
        )

    try:

        assessment = (
            LatestApplicationAssessmentResponse
            .model_validate(records[0])
        )

    except ValidationError as exc:

        raise HTTPException(
            502,
            "Invalid assessment data.",
        ) from exc

    if (
        assessment.application_id != application_id
        or assessment.job_id != job_id
        or str(assessment.generated_by) != str(owner)
        or not assessment.model_id.strip()
        or not assessment.rubric_version.strip()
    ):
        raise HTTPException(
            502,
            "Invalid assessment metadata.",
        )

    context = get_application_assessment_context(
        client_id=client_id,
        job_id=job_id,
        application_id=application_id,
        response=response,
        user=user,
    )

    try:

        context = (
            ApplicationAssessmentContextResponse
            .model_validate(context)
        )

        if (
            assessment.competency_revision
            != context.competency_revision
            or assessment.screening_revision
            != context.screening_revision
        ):
            raise ValueError("Assessment revision mismatch.")

        validate_assessment_for_framework(
            assessment.assessment_result,
            context.competency_framework,
        )

        scores = {
            item.competency_name: item.score
            for item in
            assessment.assessment_result.competencies
        }

        expected = calculate_framework_score(
            context.competency_framework,
            scores,
        )

        if (
            assessment.overall_score != expected["score"]
            or assessment.coverage != expected["coverage"]
        ):
            raise ValueError("Assessment score mismatch.")

    except (ValidationError, ValueError) as exc:

        raise HTTPException(
            502,
            "Saved assessment could not be verified.",
        ) from exc

    response.headers["Cache-Control"] = "no-store"

    return {"assessment": assessment}

class ApplicationAssessmentGenerationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssessmentSourceRecord(BaseModel):

    model_config = ConfigDict(extra="forbid")

    id: UUID
    job_id: UUID

    answers: list[CandidateAnswer] = Field(
        min_length=1,
        max_length=20,
    )

    screening_revision: int = Field(
        strict=True,
        ge=1,
    )

    cv_object_path: str

    cv_size_bytes: int = Field(
        strict=True,
        ge=1,
        le=MAX_CV_BYTES,
    )

def require_candidate_generation_privacy():
    """Stop unsafe provider work before any assessment reservation or dispatch."""
    try:
        require_verified_candidate_inputs()
    except CandidatePrivacyUnavailable:
        raise HTTPException(503, "Candidate assessment generation is unavailable pending input privacy safeguards.") from None


def require_assessment_generation_mode(application_id):

    if (
            LOCAL
            or os.getenv("CANDIDATE_ASSESSMENT_AI_ENABLED") != "true"
            or BASE.rstrip("/") not in (
            "http://127.0.0.1:54321",
            "http://localhost:54321",
    )
            or os.getenv(
        "CANDIDATE_ASSESSMENT_DEMO_APPLICATION_ID"
    ) != str(application_id)
    ):
        raise HTTPException(
            503,
            "Assessment generation is unavailable.",
        )

    model_id = os.getenv("OPENAI_MODEL", "")

    if (
            not os.getenv("OPENAI_API_KEY", "").strip()
            or not model_id.strip()
            or model_id != model_id.strip()
            or len(model_id) > 120
    ):
        raise HTTPException(
            503,
            "AI assessment is not configured.",
        )

    return model_id


def require_isolated_recruiter_assessment_access():
    if LOCAL or not is_isolated_assessment_runtime(BASE, ORIGIN):
        raise HTTPException(503, "Assessment functionality is unavailable.")


def require_recruiter_assessment_mode():
    require_isolated_recruiter_assessment_access()
    if os.getenv("CANDIDATE_ASSESSMENT_AI_ENABLED") != "true":
        raise HTTPException(503, "Assessment generation is unavailable.")
    model = os.getenv("OPENAI_MODEL", "")
    if not os.getenv("OPENAI_API_KEY", "").strip() or not model or model != model.strip() or len(model) > 120:
        raise HTTPException(503, "Assessment generation is unavailable.")
    return model

def verified_assessment_session_id(owner, token):

    # The same token must already have been verified
    # by identity() or Supabase Auth.

    try:

        claims = jwt.decode(
            token,
            options={"verify_signature": False},
        )

        session_id = UUID(claims["session_id"])

        expiry = claims["exp"]

        if (
                not session_id.int
                or claims.get("sub") != str(owner)
                or claims.get("role") != "authenticated"
                or type(expiry) is not int
                or expiry <= time.time()
        ):
            raise ValueError("Invalid recruiter session.")

        return session_id

    except (
            jwt.InvalidTokenError,
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
    ):

        raise HTTPException(
            401,
            "Recruiter session expired or invalid.",
        ) from None

def save_generated_application_assessment(
            headers,
            payload,
            rpc_name="save_application_assessment",
    ):

        try:

            upstream = httpx.request(
                "POST",
                BASE + "/rest/v1/rpc/" + rpc_name,
                headers={
                    **headers,
                    "Prefer": "return=representation",
                },
                json=payload,
                timeout=10,
                follow_redirects=False,
            )

        except httpx.RequestError:

            raise HTTPException(
                503,
                "Assessment save could not be confirmed. "
                "Reload the saved assessment before retrying.",
            ) from None

        try:

            result = upstream.json()

        except ValueError:

            raise HTTPException(
                502,
                "Invalid assessment persistence response.",
            ) from None

        if not upstream.is_success:

            if (rpc_name == "finalize_recruiter_application_assessment" and upstream.status_code == 503
                    and isinstance(result, dict) and result.get("code") == "PT503"):
                raise HTTPException(503, "Assessment functionality is unavailable.")

            if (
                    upstream.status_code in (401, 404, 409)
                    and isinstance(result, dict)
                    and result.get("code")
                    == f"PT{upstream.status_code}"
            ):
                messages = {
                    401: "Recruiter session expired or invalid.",
                    404: "Application unavailable.",
                    409: "Assessment context unavailable or changed.",
                }

                raise HTTPException(
                    upstream.status_code,
                    messages[upstream.status_code],
                )

            raise HTTPException(
                502,
                "Assessment could not be saved.",
            )

        if (
                not isinstance(result, list)
                or len(result) != 1
                or not isinstance(result[0], dict)
        ):
            raise HTTPException(
                502,
                "Invalid saved assessment response.",
            )

        return result[0]


@app.post(
    "/clients/{client_id}/jobs/{job_id}/"
    "applications/{application_id}/assessment",
    status_code=201,
)
def create_application_assessment(
            client_id: UUID,
            job_id: UUID,
            application_id: UUID,
            data: ApplicationAssessmentGenerationInput,
            response: Response,
            user=Depends(identity),
    ):

        # The legacy demo route has no database-wide reservation. Never allow
        # it to bypass the shared quota when the expanded local mode is enabled.
        if (os.getenv("RECRUITER_ASSESSMENT_DEV_ENABLED") == "true"
                or os.getenv("ASSESSMENT_ISOLATED_LOCAL_ONLY") == "true"):
            raise HTTPException(503, "Use the isolated recruiter assessment action.")
        require_candidate_generation_privacy()
        model_id = require_assessment_generation_mode(application_id)
        return _create_application_assessment_impl(client_id, job_id, application_id, response, user, model_id)


def _create_application_assessment_impl(client_id, job_id, application_id, response, user, model_id,
                                        request_id=None, on_dispatch=None):

        require_candidate_generation_privacy()
        _, token = require_owned_application_job(
            client_id,
            job_id,
            user,
        )

        owner, _ = user

        session_id = verified_assessment_session_id(
            owner,
            token,
        )

        enforce_ai_generation_rate_limit(
            user,
            "assessment",
        )

        context = get_application_assessment_context(
            client_id=client_id,
            job_id=job_id,
            application_id=application_id,
            response=response,
            user=user,
        )

        context = ApplicationAssessmentContextResponse.model_validate(
            context
        )

        records = cloud(
            "GET",
            "/rest/v1/talent_applications",
            token,
            params={
                "select": (
                    "id,job_id,answers,screening_revision,"
                    "cv_object_path,cv_size_bytes"
                ),
                "id": f"eq.{application_id}",
                "job_id": f"eq.{job_id}",
                "limit": "1",
            },
        )

        if records == []:
            raise HTTPException(
                404,
                "Application unavailable.",
            )

        if (
                not isinstance(records, list)
                or len(records) != 1
                or not isinstance(records[0], dict)
        ):
            raise HTTPException(
                502,
                "Invalid application response.",
            )

        try:

            source = AssessmentSourceRecord.model_validate(
                records[0]
            )

            if (
                    source.id != application_id
                    or source.job_id != job_id
                    or source.screening_revision
                    != context.screening_revision
                    or source.cv_object_path not in (f"{application_id}/cv.pdf", f"{application_id}/cv.docx")
            ):
                raise ValueError("Invalid application metadata.")

            build_screening_evidence(
                context.competency_framework,
                context.screening_questionnaire,
                source.answers,
            )

        except (ValidationError, ValueError):

            raise HTTPException(
                502,
                "Invalid candidate assessment sources.",
            ) from None

        headers = candidate_service_headers()

        download_args = (BASE, headers, application_id, source.cv_size_bytes)
        pdf = (download_candidate_cv(*download_args) if source.cv_object_path.endswith(".pdf")
               else download_candidate_cv(*download_args, cv_format="docx"))

        try:

            extracted = extract_candidate_cv_text(pdf)

            if (
                    not isinstance(extracted, dict)
                    or set(extracted) != {"status", "text"}
            ):
                raise ValueError("Invalid CV extraction result.")

            cv_text = extracted["text"]

            if extracted["status"] == "available":

                if (
                        not isinstance(cv_text, str)
                        or not cv_text.strip()
                        or len(cv_text) > 10000
                ):
                    raise ValueError("Invalid CV text.")

            elif extracted["status"] == "unavailable":

                if cv_text is not None:
                    raise ValueError("Invalid CV extraction status.")

            else:

                raise ValueError("Invalid CV extraction status.")

            if on_dispatch is not None:
                on_dispatch()
            generated = generate_candidate_assessment(
                context.competency_framework,
                context.screening_questionnaire,
                source.answers,
                cv_text,
            )

            if not isinstance(
                    generated,
                    CandidateAssessmentResult,
            ):
                raise ValueError("Invalid generated assessment.")

            assessment = CandidateAssessmentResult.model_validate(
                generated.model_dump()
            )

            validate_assessment_sources(
                assessment,
                context.competency_framework,
                context.screening_questionnaire,
                source.answers,
                cv_text,
            )

            scores = {
                item.competency_name: item.score
                for item in assessment.competencies
            }

            weighted = calculate_framework_score(
                context.competency_framework,
                scores,
            )

        except (
                CandidateAssessmentGenerationError,
                ValidationError,
                ValueError,
        ):

            raise HTTPException(
                502,
                "Candidate assessment could not be generated.",
            ) from None

        # Reauthenticate after the potentially slow AI operation.

        profile = cloud(
            "GET",
            "/auth/v1/user",
            token,
        )

        if (
                not isinstance(profile, dict)
                or profile.get("id") != str(owner)
        ):
            raise HTTPException(
                401,
                "Recruiter session expired or invalid.",
            )

        if verified_assessment_session_id(
                owner,
                token,
        ) != session_id:
            raise HTTPException(
                401,
                "Recruiter session changed.",
            )

        # Recheck access to the historical snapshot.

        current_context = get_application_assessment_context(
            client_id=client_id,
            job_id=job_id,
            application_id=application_id,
            response=response,
            user=user,
        )

        current_context = (
            ApplicationAssessmentContextResponse
            .model_validate(current_context)
        )

        if current_context != context:
            raise HTTPException(
                409,
                "Assessment context changed.",
            )

        if request_id is not None:
            # This recheck is not an atomic Storage/Postgres snapshot. A
            # fully atomic guarantee requires immutable CV object versions.
            current_records = cloud(
                "GET", "/rest/v1/talent_applications", token,
                params={"select": "id,job_id,answers,screening_revision,cv_object_path,cv_size_bytes",
                        "id": f"eq.{application_id}", "job_id": f"eq.{job_id}", "limit": "1"},
            )
            try:
                if not isinstance(current_records, list) or len(current_records) != 1 or not isinstance(current_records[0], dict):
                    raise ValueError("Application source unavailable.")
                current_source = AssessmentSourceRecord.model_validate(current_records[0])
                if current_source != source or current_records[0] != records[0]:
                    raise ValueError("Application source changed.")
            except (ValidationError, ValueError):
                raise HTTPException(409, "Application source changed or could not be confirmed. Reload before retrying.") from None
            current_pdf = download_candidate_cv(BASE, headers, application_id, current_source.cv_size_bytes)
            if hashlib.sha256(current_pdf).digest() != hashlib.sha256(pdf).digest():
                raise HTTPException(409, "Application source changed or could not be confirmed. Reload before retrying.")

        assessment_id = request_id or uuid4()

        payload = {
            "p_assessment_id": str(assessment_id),
            "p_client_id": str(client_id),
            "p_job_id": str(job_id),
            "p_application_id": str(application_id),
            "p_recruiter_id": str(owner),
            "p_session_id": str(session_id),
            "p_expected_competency_revision":
                context.competency_revision,
            "p_expected_screening_revision":
                context.screening_revision,
            "p_model_id": model_id,
            "p_rubric_version": "v1",
            "p_assessment_result":
                assessment.model_dump(mode="json"),
            "p_cv_text_available": cv_text is not None,
        }

        if request_id is None:
            saved = save_generated_application_assessment(headers, payload)
        else:
            saved = save_generated_application_assessment(headers, payload, "finalize_recruiter_application_assessment")

        try:

            saved = dict(saved)

            saved["assessment_id"] = saved.pop("id")
            saved["job_id"] = str(job_id)

            saved["competency_revision"] = (
                context.competency_revision
            )

            saved["screening_revision"] = (
                context.screening_revision
            )

            result = LatestApplicationAssessmentResponse.model_validate(
                saved
            )

            if (
                    result.assessment_id != assessment_id
                    or result.application_id != application_id
                    or str(result.generated_by) != str(owner)
                    or result.model_id != model_id
                    or result.rubric_version != "v1"
                    or result.assessment_result != assessment
                    or result.overall_score != weighted["score"]
                    or result.coverage != weighted["coverage"]
                    or result.cv_text_available != (cv_text is not None)
            ):
                raise ValueError("Saved assessment mismatch.")

        except (ValidationError, ValueError, KeyError):

            raise HTTPException(
                502,
                "Saved assessment could not be verified.",
            ) from None

        response.headers["Cache-Control"] = "no-store"

        return {"assessment": result}


class RecruiterAssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID


def assessment_service_rpc(name, payload):
    try:
        upstream = httpx.request("POST", BASE + "/rest/v1/rpc/" + name,
                                 headers=candidate_service_headers(), json=payload,
                                 timeout=10, follow_redirects=False, trust_env=False)
    except httpx.RequestError:
        raise HTTPException(503, "Assessment save could not be confirmed. Reload before retrying.") from None
    try:
        value = upstream.json()
    except ValueError:
        raise HTTPException(502, "Invalid assessment service response.") from None
    if not upstream.is_success:
        if (upstream.status_code in (401, 404, 409, 422, 503) or (name.startswith(("psych_", "shortlist_", "manager_")) and upstream.status_code == 429)) and isinstance(value, dict) and value.get("code") == f"PT{upstream.status_code}":
            raise HTTPException(upstream.status_code, "Assessment could not be confirmed. Reload before retrying.")
        raise HTTPException(502, "Assessment could not be confirmed. Reload before retrying.")
    return value


def fail_assessment_request(name, request_id, owner, session_id):
    try:
        assessment_service_rpc(name, {"p_request_id": str(request_id), "p_recruiter_id": str(owner),
                                      "p_session_id": str(session_id)})
    except Exception:
        # A failed cleanup never permits the same request ID to dispatch twice.
        pass


def require_assessment_service_ready():
    # Verify both the configuration and the actual local service-role grant
    # before consuming a reservation or sending candidate evidence upstream.
    try:
        candidate_service_headers()
        ready = assessment_service_rpc("check_recruiter_assessment_service", {})
    except HTTPException:
        raise HTTPException(503, "Assessment service is unavailable.") from None
    if ready is not True:
        raise HTTPException(503, "Assessment service is unavailable.")


@app.get("/clients/{client_id}/jobs/{job_id}/applications/{application_id}/assessment/versions/{assessment_id}")
def get_application_assessment_version(client_id: UUID, job_id: UUID, application_id: UUID,
                                       assessment_id: UUID, response: Response, user=Depends(identity)):
    require_isolated_recruiter_assessment_access()
    _, token = require_owned_application_job(client_id, job_id, user)
    records = cloud("POST", "/rest/v1/rpc/get_recruiter_application_assessment_version", token,
                    json={"p_client_id": str(client_id), "p_job_id": str(job_id),
                          "p_application_id": str(application_id), "p_assessment_id": str(assessment_id)})
    if records == []:
        raise HTTPException(404, "Assessment unavailable.")
    try:
        if not isinstance(records, list) or len(records) != 1:
            raise ValueError("Invalid assessment response.")
        result = LatestApplicationAssessmentResponse.model_validate(records[0])
        context = ApplicationAssessmentContextResponse.model_validate(get_application_assessment_context(
            client_id, job_id, application_id, response, user))
        if (result.assessment_id != assessment_id or result.application_id != application_id or result.job_id != job_id
                or str(result.generated_by) != str(user[0]) or result.competency_revision != context.competency_revision
                or result.screening_revision != context.screening_revision or not result.model_id.strip()
                or not result.rubric_version.strip()):
            raise ValueError("Invalid assessment metadata.")
        validate_assessment_for_framework(result.assessment_result, context.competency_framework)
        weighted = calculate_framework_score(context.competency_framework,
                   {item.competency_name: item.score for item in result.assessment_result.competencies})
        if result.overall_score != weighted["score"] or result.coverage != weighted["coverage"]:
            raise ValueError("Invalid assessment score.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Saved assessment could not be verified.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"assessment": result}


class AssessmentVersionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    generated_at: AwareDatetime
    model_id: str = Field(min_length=1, max_length=120)
    rubric_version: str = Field(min_length=1, max_length=64)
    overall_score: float | None = Field(ge=0, le=100, allow_inf_nan=False)
    coverage: float = Field(ge=0, le=100, allow_inf_nan=False)
    generated_by: UUID


class AssessmentVersionList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessments: list[AssessmentVersionSummary] = Field(max_length=25)
    has_more: bool = Field(strict=True)


@app.get("/clients/{client_id}/jobs/{job_id}/applications/{application_id}/assessment/history")
def list_application_assessment_versions(client_id: UUID, job_id: UUID, application_id: UUID, response: Response,
                                         offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    require_isolated_recruiter_assessment_access()
    _, token = require_owned_application_job(client_id, job_id, user)
    raw = cloud("POST", "/rest/v1/rpc/list_recruiter_application_assessments", token,
                json={"p_client_id": str(client_id), "p_job_id": str(job_id),
                      "p_application_id": str(application_id), "p_offset": offset})
    try:
        result = AssessmentVersionList.model_validate(raw)
        if any(str(item.generated_by) != str(user[0]) for item in result.assessments):
            raise ValueError("Invalid owner.")
    except (ValidationError, ValueError):
        raise HTTPException(502, "Invalid assessment history response.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/applications/{application_id}/assessment/generate", status_code=201)
def generate_recruiter_application_assessment(client_id: UUID, job_id: UUID, application_id: UUID,
                                              data: RecruiterAssessmentRequest, response: Response,
                                              user=Depends(identity)):
    require_candidate_generation_privacy()
    model = require_recruiter_assessment_mode()
    _, token = require_owned_application_job(client_id, job_id, user)
    owner = user[0]
    session_id = verified_assessment_session_id(owner, token)
    require_assessment_service_ready()
    context = ApplicationAssessmentContextResponse.model_validate(get_application_assessment_context(
        client_id, job_id, application_id, response, user))
    retry = _assessment_dispatch_limiter.acquire()
    if retry:
        raise HTTPException(429, "Assessment capacity is temporarily unavailable.", headers={"Retry-After": str(retry)})
    created = False
    dispatch = {"started": False}
    try:
        reservation = cloud("POST", "/rest/v1/rpc/reserve_recruiter_application_assessment", token,
            json={"p_client_id": str(client_id), "p_job_id": str(job_id), "p_application_id": str(application_id),
                  "p_request_id": str(data.request_id), "p_expected_competency_revision": context.competency_revision,
                  "p_expected_screening_revision": context.screening_revision})
        if not isinstance(reservation, dict) or set(reservation) != {"state", "assessment_id"}:
            raise HTTPException(503, "Assessment could not be confirmed. Reload before retrying.")
        if reservation["state"] == "complete" and reservation["assessment_id"] == str(data.request_id):
            return get_application_assessment_version(client_id, job_id, application_id, data.request_id, response, user)
        if reservation["state"] == "pending" and reservation["assessment_id"] is None:
            raise HTTPException(409, "Assessment request is still pending. Reload or contact the local operator.")
        if reservation["state"] == "failed" and reservation["assessment_id"] is None:
            raise HTTPException(409, "Assessment request failed before dispatch. Reload before starting a new attempt.")
        if reservation["state"] != "created" or reservation["assessment_id"] is not None:
            raise HTTPException(503, "Assessment could not be confirmed. Reload before retrying.")
        created = True
        return _create_application_assessment_impl(client_id, job_id, application_id, response, user, model,
            data.request_id, lambda: dispatch.__setitem__("started", True))
    except Exception:
        if created and not dispatch["started"]:
            fail_assessment_request("fail_recruiter_application_assessment", data.request_id, owner, session_id)
        raise
    finally:
        _assessment_dispatch_limiter.release()


# Bulk is a separate opt-in, even when ordinary development assessments are
# enabled. The worker is a separate process and has no live-provider path.
def require_bulk_assessment_mode():
    require_isolated_recruiter_assessment_access()
    if os.getenv("BULK_ASSESSMENT_FIXTURES_ENABLED") != "true":
        raise HTTPException(503, "Fictional bulk assessment is unavailable.")


class BulkSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["apply", "hunt"]
    candidate_id: UUID


class BulkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: UUID
    items: list[BulkSelection] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_candidates(self):
        if len({(item.kind, item.candidate_id) for item in self.items}) != len(self.items):
            raise ValueError("Duplicate candidate.")
        return self


BulkState = Literal["pending", "processing", "completed", "failed", "cancelled"]


class BulkItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    kind: Literal["apply", "hunt"]
    candidate_id: UUID
    state: BulkState
    started: bool = Field(strict=True)
    assessment_id: UUID | None


class BulkJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    state: BulkState
    items: list[BulkItem] = Field(max_length=100)

    @model_validator(mode="after")
    def valid_items(self):
        if not self.items and self.state != "cancelled":
            raise ValueError("Only a cancelled request may have no items.")
        if len({x.id for x in self.items}) != len(self.items) or len({(x.kind, x.candidate_id) for x in self.items}) != len(self.items):
            raise ValueError("Duplicate candidate or item.")
        if any((x.state == "completed") != (x.assessment_id is not None) for x in self.items):
            raise ValueError("Invalid assessment status.")
        if any((x.state == "completed" and (not x.started or x.assessment_id != x.id))
               or (x.state in ("pending", "cancelled", "failed") and x.started) for x in self.items):
            raise ValueError("Invalid dispatch status.")
        if self.items:
            states = {x.state for x in self.items}
            derived = next((s for s in ("processing", "pending", "failed", "cancelled") if s in states), "completed")
            if self.state != derived:
                raise ValueError("Invalid batch progress.")
        return self


class BulkJobSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    state: BulkState
    created_at: AwareDatetime


class BulkJobList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    jobs: list[BulkJobSummary] = Field(max_length=25)
    has_more: bool = Field(strict=True)


def bulk_rpc(name, client_id, job_id, user, extra=None):
    require_bulk_assessment_mode()
    _, token = require_owned_application_job(client_id, job_id, user)
    return cloud("POST", "/rest/v1/rpc/" + name, token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), **(extra or {})})


def validate_bulk_job(raw, batch_id):
    try:
        job = BulkJob.model_validate(raw)
        if job.id != batch_id:
            raise ValueError("Invalid batch id.")
        if any(item.kind == "hunt" for item in job.items) and os.getenv("HUNT_ENABLED") != "true":
            raise HTTPException(503, "HUNT functionality is unavailable.")
        return job
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Bulk assessment could not be confirmed.") from None


@app.post("/clients/{client_id}/jobs/{job_id}/bulk-assessments")
def create_bulk_assessment(client_id: UUID, job_id: UUID, data: BulkCreate, response: Response, user=Depends(identity)):
    if any(item.kind == "hunt" for item in data.items) and os.getenv("HUNT_ENABLED") != "true":
        raise HTTPException(503, "HUNT functionality is unavailable.")
    raw = bulk_rpc("create_bulk_assessment", client_id, job_id, user, {
        "p_batch_id": str(data.batch_id), "p_items": [item.model_dump(mode="json") for item in data.items]})
    job = validate_bulk_job(raw, data.batch_id)
    if [(x.kind, x.candidate_id) for x in job.items] != [(x.kind, x.candidate_id) for x in data.items]:
        raise HTTPException(502, "Bulk assessment could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return job


@app.get("/clients/{client_id}/jobs/{job_id}/bulk-assessments")
def list_bulk_assessments(client_id: UUID, job_id: UUID, response: Response,
                          offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    raw = bulk_rpc("list_bulk_assessments", client_id, job_id, user, {"p_offset": offset})
    try:
        result = BulkJobList.model_validate(raw)
        if len({x.id for x in result.jobs}) != len(result.jobs):
            raise ValueError("Duplicate job.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Invalid bulk assessment history.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/clients/{client_id}/jobs/{job_id}/bulk-assessments/{batch_id}")
def get_bulk_assessment(client_id: UUID, job_id: UUID, batch_id: UUID, response: Response, user=Depends(identity)):
    job = validate_bulk_job(bulk_rpc("get_bulk_assessment", client_id, job_id, user, {"p_batch_id": str(batch_id)}), batch_id)
    response.headers["Cache-Control"] = "no-store"
    return job


@app.post("/clients/{client_id}/jobs/{job_id}/bulk-assessments/{batch_id}/cancel")
def cancel_bulk_assessment(client_id: UUID, job_id: UUID, batch_id: UUID, response: Response, user=Depends(identity)):
    # The selected items are immutable. Check HUNT's runtime gate before the
    # mutation, not merely while parsing the cancellation response.
    validate_bulk_job(bulk_rpc("get_bulk_assessment", client_id, job_id, user, {"p_batch_id": str(batch_id)}), batch_id)
    job = validate_bulk_job(bulk_rpc("cancel_bulk_assessment", client_id, job_id, user, {"p_batch_id": str(batch_id)}), batch_id)
    response.headers["Cache-Control"] = "no-store"
    return job


@app.post("/clients/{client_id}/jobs/{job_id}/bulk-assessments/{batch_id}/reconcile")
def reconcile_bulk_assessment(client_id: UUID, job_id: UUID, batch_id: UUID, response: Response, user=Depends(identity)):
    # Existing HUNT jobs must pass the runtime gate before any reconciliation
    # call. A 404 is not proof of absence: the RPC serializes against a late
    # create and either returns that job or records a permanent cancellation.
    try:
        raw = bulk_rpc("get_bulk_assessment", client_id, job_id, user, {"p_batch_id": str(batch_id)})
        validate_bulk_job(raw, batch_id)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
    job = validate_bulk_job(bulk_rpc("reconcile_bulk_assessment", client_id, job_id, user, {"p_batch_id": str(batch_id)}), batch_id)
    response.headers["Cache-Control"] = "no-store"
    return job


# Psychometric assessments are deliberately isolated and require separate opt-in.
# Applicant capabilities are opaque, scoped to one assignment and never appear
# in paths, queries or access logs. Only their digest is sent to the database.
class _PsychometricCandidateLimiter(_LoginRateLimiter):
    PAIR_LIMIT = 20
    IP_LIMIT = 60


_psychometric_limiter = _PsychometricCandidateLimiter()


def require_psychometric_mode():
    require_isolated_recruiter_assessment_access()
    if os.getenv("PSYCHOMETRIC_DEV_ENABLED") != "true":
        raise HTTPException(503, "Psychometric assessment is unavailable.")


def require_psychometric_hunt(kind):
    if kind == "hunt" and os.getenv("HUNT_ENABLED") != "true":
        raise HTTPException(503, "HUNT functionality is unavailable.")


def _psych_owner_rpc(name, client_id, job_id, user, extra=None):
    require_psychometric_mode()
    _, token = require_owned_application_job(client_id, job_id, user)
    return cloud("POST", "/rest/v1/rpc/" + name, token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), **(extra or {})})


def _psych_owner_service_rpc(name, client_id, job_id, user, extra=None):
    """Use the service role for capability issuance after checking the owner."""
    require_psychometric_mode()
    require_owned_application_job(client_id, job_id, user)
    actor, token = user
    session = verified_assessment_session_id(actor, token)
    return assessment_service_rpc(name, {"p_client_id": str(client_id), "p_job_id": str(job_id),
        "p_actor_id": str(actor), "p_session_id": str(session), **(extra or {})})


class PsychTemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: UUID
    expected_version: int = Field(strict=True, ge=0, le=2147483646)
    kind: Literal["leadership", "saboteur", "integrated"]
    layer: Literal["foundation", "management", "executive"]
    label: str = Field(strict=True, min_length=1, max_length=150)

    @field_validator("label")
    @classmethod
    def valid_label(cls, value):
        if value != value.strip() or not value or any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("Invalid label")
        return value


class PsychAssignInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignment_id: UUID
    candidate_kind: Literal["apply", "hunt"]
    candidate_id: UUID
    template_id: UUID
    template_version: int = Field(strict=True, ge=1, le=2147483647)


class PsychLinkRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)
    expected_response_version: int = Field(strict=True, ge=0, le=2147483646)


class PsychAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(strict=True, min_length=1, max_length=64)
    value: StrictStr | StrictInt


class PsychSubmitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_version: int = Field(strict=True, ge=0, le=2147483646)
    responses: list[PsychAnswer] = Field(min_length=1, max_length=23)


class PsychAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    status: Literal["pending", "completed", "revoked"]
    candidate_kind: Literal["apply", "hunt"]
    candidate_id: UUID
    template_id: UUID
    template_version: int = Field(strict=True, ge=1, le=2147483647)
    template_kind: Literal["leadership", "saboteur", "integrated"]
    layer: Literal["foundation", "management", "executive"]
    source_version: str = Field(strict=True, min_length=1, max_length=100)
    response_version: int = Field(strict=True, ge=0, le=2147483647)
    link_revision: int = Field(strict=True, ge=0, le=2147483647)


def _psych_assignment(raw, expected_id=None):
    try:
        if not isinstance(raw, dict):
            raise ValueError("Invalid assignment")
        fields = ("id", "status", "candidate_kind", "candidate_id", "template_id", "template_version", "template_kind", "layer", "source_version", "response_version", "link_revision")
        out = PsychAssignment.model_validate({key: raw[key] for key in fields})
        if expected_id is not None and out.id != expected_id:
            raise ValueError("Invalid assignment identity")
        require_psychometric_hunt(out.candidate_kind)
        source_template(out.layer, out.template_kind, out.source_version)
        return {**out.model_dump(mode="json"), "source_kind": source_kind(out.source_version)}
    except (ValidationError, ValueError, TypeError, KeyError):
        raise HTTPException(502, "Psychometric assessment could not be confirmed.") from None


def _psych_template(raw):
    try:
        if not isinstance(raw, dict):
            raise ValueError("Invalid template")
        if set(raw) == {"id", "version", "kind", "label", "spec"}:
            if validate_source_template(raw["spec"]) != raw["kind"]:
                raise ValueError("Invalid source")
            layer, source_version = raw["spec"]["layer"], raw["spec"]["source_version"]
        elif set(raw) == {"id", "version", "kind", "label", "layer", "source_version"}:
            layer, source_version = raw["layer"], raw["source_version"]
            # Metadata is only valid when the referenced registered source exists.
            source_template(layer, raw["kind"], source_version)
        else:
            raise ValueError("Invalid template")
        template_id = UUID(raw["id"])
        version = raw["version"]
        if not template_id.int or type(version) is not int or not 1 <= version <= 2147483647:
            raise ValueError("Invalid version")
        if not isinstance(raw["label"], str) or not raw["label"] or len(raw["label"]) > 150:
            raise ValueError("Invalid label")
        return {"id": str(template_id), "version": version, "kind": raw["kind"],
                "label": raw["label"], "layer": layer,
                "source_version": source_version, "source_kind": source_kind(source_version)}
    except (ValueError, TypeError, KeyError):
        raise HTTPException(502, "Assessment template could not be confirmed.") from None


def _psych_validated_result(result, responses=None):
    """Reject malformed or fabricated result shapes; recompute from source keys."""
    try:
        if not isinstance(result, dict) or set(result) != {"schema_version", "source", "source_version", "layer", "validity", "leadership", "saboteur"}:
            raise ValueError("Invalid result")
        if type(result["schema_version"]) is not int or result["schema_version"] != 1:
            raise ValueError("Invalid result version")
        leadership, saboteur = result["leadership"], result["saboteur"]
        kind = "integrated" if leadership is not None and saboteur is not None else "leadership" if leadership is not None else "saboteur" if saboteur is not None else None
        spec = source_template(result["layer"], kind, result["source_version"])
        if responses is None:
            dimensions = leadership["dimensions"] if leadership is not None else []
            patterns = saboteur["patterns"] if saboteur is not None else []
            if not isinstance(dimensions, list) or not isinstance(patterns, list):
                raise ValueError("Invalid result detail")
            dims = {x["item_id"]: x for x in dimensions}
            pats = {x["pattern"]: x for x in patterns}
            if len(dims) != len(dimensions) or len(pats) != len(patterns):
                raise ValueError("Duplicate result detail")
            responses = []
            for item in spec["items"]:
                if item["part"] == "A":
                    row = dims[item["id"]]
                    if set(row) != {"item_id", "dimension", "score"} or row["dimension"] != item["dimension"] or type(row["score"]) is not int:
                        raise ValueError("Invalid dimension")
                    value = next(x["id"] for x in item["options"] if x["score"] == row["score"])
                elif item["part"] == "B":
                    row = pats[item["pattern"]]
                    if set(row) != {"pattern", "rating", "band"} or type(row["rating"]) is not int:
                        raise ValueError("Invalid pattern")
                    value = row["rating"]
                else:
                    value = "Not interpreted."
                responses.append({"item_id": item["id"], "value": value})
        if saboteur is not None and (type(saboteur.get("ties_unresolved")) is not bool or type(saboteur.get("no_dominant_pattern")) is not bool):
            raise ValueError("Invalid pattern flags")
        checked = validate_responses(spec, responses)
        expected = score_responses(spec, checked)
        # Python considers booleans equal to 0/1, so reject boolean numeric
        # values before comparing an upstream result with the recomputation.
        def reject_booleans(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if isinstance(child, bool) and key not in ("ties_unresolved", "no_dominant_pattern"):
                        raise ValueError("Invalid numeric value")
                    reject_booleans(child)
            elif isinstance(value, list):
                for child in value:
                    reject_booleans(child)
        reject_booleans(result)
        if expected != result:
            raise ValueError("Result does not match authorized scoring")
        return result
    except (ValueError, TypeError, KeyError, StopIteration):
        raise HTTPException(502, "Assessment result could not be confirmed.") from None


def _psych_candidate_capability(credentials, request):
    if credentials is None or not isinstance(credentials.credentials, str):
        raise HTTPException(401, "Assessment link unavailable.")
    token = credentials.credentials
    if len(token) != 43 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in token):
        raise HTTPException(401, "Assessment link unavailable.")
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    retry = _psychometric_limiter.retry_after(_auth_client_host(request), digest)
    if retry:
        raise HTTPException(429, "Assessment temporarily unavailable.", headers={"Retry-After": str(retry)})
    return digest


def _psych_context(capability_hash):
    require_psychometric_mode()
    raw = assessment_service_rpc("psych_candidate_context", {"p_capability_hash": capability_hash})
    try:
        if not isinstance(raw, dict) or set(raw) != {"id", "status", "response_version", "presentation", "spec", "candidate_kind"}:
            raise ValueError("Invalid context")
        assignment_id = UUID(raw["id"])
        if not assignment_id.int or raw["status"] not in ("pending", "completed") or type(raw["response_version"]) is not int or not 0 <= raw["response_version"] <= 2147483647:
            raise ValueError("Invalid context")
        if raw["candidate_kind"] not in ("apply", "hunt"):
            raise ValueError("Invalid source")
        require_psychometric_hunt(raw["candidate_kind"])
        validate_source_template(raw["spec"])
        safe_items = validate_presentation(raw["spec"], raw["presentation"])
        return assignment_id, raw["status"], raw["response_version"], safe_items, raw["spec"]
    except (ValueError, TypeError, KeyError):
        raise HTTPException(502, "Assessment link could not be confirmed.") from None


@app.get("/clients/{client_id}/jobs/{job_id}/psychometric/templates")
def psychometric_list_templates(client_id: UUID, job_id: UUID, response: Response, user=Depends(identity)):
    raw = _psych_owner_rpc("psych_list_templates", client_id, job_id, user)
    if not isinstance(raw, dict) or set(raw) != {"templates"} or not isinstance(raw["templates"], list) or len(raw["templates"]) > 100:
        raise HTTPException(502, "Assessment templates could not be confirmed.")
    templates = [_psych_template(x) for x in raw["templates"]]
    if len({x["id"] for x in templates}) != len(templates):
        raise HTTPException(502, "Assessment templates could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"templates": templates}


@app.post("/clients/{client_id}/jobs/{job_id}/psychometric/templates")
def psychometric_save_template(client_id: UUID, job_id: UUID, data: PsychTemplateInput, response: Response, user=Depends(identity)):
    require_psychometric_mode()
    require_owned_application_job(client_id, job_id, user)
    actor, token = user
    session = verified_assessment_session_id(actor, token)
    raw = assessment_service_rpc("psych_save_template", {
        "p_client_id": str(client_id), "p_job_id": str(job_id), "p_template_id": str(data.template_id),
        "p_expected_version": data.expected_version, "p_kind": data.kind, "p_label": data.label,
        "p_spec": source_template(data.layer, data.kind), "p_actor_id": str(actor), "p_session_id": str(session)})
    template = _psych_template(raw)
    if (template["id"] != str(data.template_id) or template["version"] != data.expected_version + 1
            or template["layer"] != data.layer or template["kind"] != data.kind or template["label"] != data.label):
        raise HTTPException(502, "Assessment template could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return template


@app.post("/clients/{client_id}/jobs/{job_id}/psychometric/assignments")
def psychometric_assign(client_id: UUID, job_id: UUID, data: PsychAssignInput, response: Response, user=Depends(identity)):
    require_psychometric_hunt(data.candidate_kind)
    capability = secrets.token_urlsafe(32)
    raw = _psych_owner_service_rpc("psych_assign", client_id, job_id, user, {
        "p_assignment_id": str(data.assignment_id), "p_candidate_kind": data.candidate_kind,
        "p_candidate_id": str(data.candidate_id), "p_template_id": str(data.template_id),
        "p_template_version": data.template_version, "p_capability_hash": hashlib.sha256(capability.encode("ascii")).hexdigest()})
    assignment = _psych_assignment(raw, data.assignment_id)
    if (assignment["candidate_kind"] != data.candidate_kind or assignment["candidate_id"] != str(data.candidate_id)
            or assignment["template_id"] != str(data.template_id) or assignment["template_version"] != data.template_version
            or assignment["status"] != "pending" or assignment["response_version"] != 0 or assignment["link_revision"] != 0):
        raise HTTPException(502, "Assignment could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"assignment": assignment, "capability": capability}


@app.get("/clients/{client_id}/jobs/{job_id}/psychometric/assignments")
def psychometric_list_assignments(client_id: UUID, job_id: UUID, response: Response,
                                  candidate_kind: Literal["apply", "hunt"], candidate_id: UUID, user=Depends(identity)):
    require_psychometric_hunt(candidate_kind)
    raw = _psych_owner_rpc("psych_list_assignments", client_id, job_id, user,
                           {"p_candidate_kind": candidate_kind, "p_candidate_id": str(candidate_id)})
    if not isinstance(raw, dict) or set(raw) != {"assignments"} or not isinstance(raw["assignments"], list) or len(raw["assignments"]) > 100:
        raise HTTPException(502, "Assignments could not be confirmed.")
    records = []
    for item in raw["assignments"]:
        assignment = _psych_assignment(item)
        if assignment["candidate_kind"] != candidate_kind or assignment["candidate_id"] != str(candidate_id):
            raise HTTPException(502, "Assignments could not be confirmed.")
        result = item.get("latest_result")
        if result is not None:
            result = _psych_validated_result(result)
            result_kind = "integrated" if result["leadership"] is not None and result["saboteur"] is not None else "leadership" if result["leadership"] is not None else "saboteur"
            if (result["source_version"] != assignment["source_version"] or result["layer"] != assignment["layer"]
                    or result_kind != assignment["template_kind"]):
                raise HTTPException(502, "Assessment result could not be confirmed.")
        if (assignment["response_version"] == 0 and result is not None) or (assignment["response_version"] > 0 and result is None):
            raise HTTPException(502, "Assessment result could not be confirmed.")
        if assignment["status"] == "completed" and assignment["response_version"] < 1:
            raise HTTPException(502, "Assessment result could not be confirmed.")
        records.append({**assignment, "latest_result": result})
    if len({x["id"] for x in records}) != len(records):
        raise HTTPException(502, "Assignments could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"assignments": records}


def _psych_existing_assignment(client_id, job_id, assignment_id, user):
    raw = _psych_owner_rpc("psych_get_assignment", client_id, job_id, user, {"p_assignment_id": str(assignment_id)})
    return _psych_assignment(raw, assignment_id)


@app.post("/clients/{client_id}/jobs/{job_id}/psychometric/assignments/{assignment_id}/rotate")
def psychometric_rotate(client_id: UUID, job_id: UUID, assignment_id: UUID, data: PsychLinkRevision, response: Response, user=Depends(identity)):
    before = _psych_existing_assignment(client_id, job_id, assignment_id, user)
    if (before["link_revision"] != data.expected_revision or
            before["response_version"] != data.expected_response_version):
        raise HTTPException(409, "Assessment changed. Reload before retrying.")
    capability = secrets.token_urlsafe(32)
    raw = _psych_owner_service_rpc("psych_rotate_capability", client_id, job_id, user, {
        "p_assignment_id": str(assignment_id), "p_expected_revision": data.expected_revision, "p_expected_response_version": data.expected_response_version, "p_capability_hash": hashlib.sha256(capability.encode("ascii")).hexdigest()})
    assignment = _psych_assignment(raw, assignment_id)
    if any(assignment[k] != before[k] for k in ("candidate_kind", "candidate_id", "template_id", "template_version", "template_kind", "layer", "source_version", "response_version")) or assignment["status"] != "pending" or assignment["link_revision"] != data.expected_revision + 1:
        raise HTTPException(502, "Assessment link could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"assignment": assignment, "capability": capability}


@app.post("/clients/{client_id}/jobs/{job_id}/psychometric/assignments/{assignment_id}/revoke")
def psychometric_revoke(client_id: UUID, job_id: UUID, assignment_id: UUID, data: PsychLinkRevision, response: Response, user=Depends(identity)):
    before = _psych_existing_assignment(client_id, job_id, assignment_id, user)
    if (before["link_revision"] != data.expected_revision or
            before["response_version"] != data.expected_response_version):
        raise HTTPException(409, "Assessment changed. Reload before retrying.")
    raw = _psych_owner_rpc("psych_revoke", client_id, job_id, user, {
        "p_assignment_id": str(assignment_id), "p_expected_revision": data.expected_revision, "p_expected_response_version": data.expected_response_version})
    assignment = _psych_assignment(raw, assignment_id)
    if (any(assignment[k] != before[k] for k in ("candidate_kind", "candidate_id", "template_id", "template_version", "template_kind", "layer", "source_version", "response_version"))
            or assignment["status"] != "revoked" or assignment["link_revision"] != data.expected_revision + (0 if before["status"] == "revoked" else 1)):
        raise HTTPException(502, "Assessment link could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"assignment": assignment}


@app.get("/clients/{client_id}/jobs/{job_id}/psychometric/assignments/{assignment_id}/history")
def psychometric_history(client_id: UUID, job_id: UUID, assignment_id: UUID, response: Response, user=Depends(identity)):
    expected = _psych_existing_assignment(client_id, job_id, assignment_id, user)
    raw = _psych_owner_rpc("psych_get_history", client_id, job_id, user, {"p_assignment_id": str(assignment_id)})
    if not isinstance(raw, dict) or set(raw) != {"assignment", "versions", "events"} or not isinstance(raw["versions"], list) or len(raw["versions"]) > 100 or not isinstance(raw["events"], list) or len(raw["events"]) > 300:
        raise HTTPException(502, "Assessment history could not be confirmed.")
    assignment = _psych_assignment(raw["assignment"], assignment_id)
    if any(assignment[k] != expected[k] for k in ("candidate_kind", "candidate_id", "template_id", "template_version", "template_kind", "layer", "source_version")):
        raise HTTPException(502, "Assessment history could not be confirmed.")
    try:
        versions = []
        history_source = None
        for v in raw["versions"]:
            if (not isinstance(v, dict) or set(v) != {"version", "responses", "result", "submitted_at"}
                    or type(v["version"]) is not int or v["version"] < 1 or not isinstance(v["submitted_at"], str)):
                raise ValueError("Invalid history version")
            datetime.fromisoformat(v["submitted_at"].replace("Z", "+00:00"))
            _psych_validated_result(v["result"], v["responses"])
            r = v["result"]
            kind = "integrated" if r["leadership"] is not None and r["saboteur"] is not None else "leadership" if r["leadership"] is not None else "saboteur"
            source_identity = (r["source_version"], r["layer"], kind)
            if (source_identity != (assignment["source_version"], assignment["layer"], assignment["template_kind"])
                    or (history_source is not None and source_identity != history_source)):
                raise ValueError("History template changed")
            history_source = source_identity
            versions.append({"version": v["version"], "responses": v["responses"], "result": v["result"], "submitted_at": v["submitted_at"]})
        if [v["version"] for v in versions] != list(range(assignment["response_version"], 0, -1)):
            raise ValueError("Incomplete history")
        if assignment["status"] == "completed" and not versions:
            raise ValueError("Missing completed result")
        items = []
        if history_source is not None:
            source_version, layer, kind = history_source
            spec = source_template(layer, kind, source_version)
            for item in spec["items"]:
                public = {"id": item["id"], "part": item["part"], "stem": item["stem"]}
                if item["part"] == "A":
                    public["options"] = [{"id": option["id"], "text": option["text"]} for option in item["options"]]
                items.append(public)
            validate_presentation(spec, items)
        events = []
        for event in raw["events"]:
            if (not isinstance(event, dict) or set(event) != {"action", "actor_id", "created_at"}
                    or not isinstance(event["action"], str) or not 1 <= len(event["action"]) <= 80
                    or not isinstance(event["created_at"], str)):
                raise ValueError("Invalid history event")
            actor_id = None if event["actor_id"] is None else str(UUID(event["actor_id"]))
            datetime.fromisoformat(event["created_at"].replace("Z", "+00:00"))
            events.append({"action": event["action"], "actor_id": actor_id, "created_at": event["created_at"]})
    except (ValueError, TypeError, KeyError):
        raise HTTPException(502, "Assessment history could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"assignment": assignment, "versions": versions, "events": events, "items": items}


@app.post("/psychometric/candidate/view")
def psychometric_candidate_view(request: Request, response: Response, credentials: HTTPAuthorizationCredentials = Depends(psychometric_bearer)):
    require_psychometric_mode()
    cap = _psych_candidate_capability(credentials, request)
    assignment_id, status, version, items, spec = _psych_context(cap)
    response.headers["Cache-Control"] = "no-store"
    data = {"assignment_id": str(assignment_id), "status": status, "response_version": version, "source_kind": source_kind(spec["source_version"])}
    if status == "pending":
        data["items"] = items
    return data


@app.post("/psychometric/candidate/submit")
def psychometric_candidate_submit(data: PsychSubmitInput, request: Request, response: Response, credentials: HTTPAuthorizationCredentials = Depends(psychometric_bearer)):
    require_psychometric_mode()
    cap = _psych_candidate_capability(credentials, request)
    assignment_id, status, version, _, spec = _psych_context(cap)
    if status == "pending" and version != data.expected_version:
        raise HTTPException(409, "Assessment changed. Reload before submitting.")
    try:
        answers = validate_responses(spec, [x.model_dump(mode="json") for x in data.responses])
        result = score_responses(spec, answers)
    except ValueError:
        raise HTTPException(422, "Assessment responses are invalid or incomplete.") from None
    raw = assessment_service_rpc("psych_submit", {"p_capability_hash": cap, "p_request_id": str(data.request_id),
                                  "p_expected_version": data.expected_version, "p_responses": answers, "p_result": result})
    try:
        if (not isinstance(raw, dict) or set(raw) != {"id", "status", "response_version"}
                or UUID(raw["id"]) != assignment_id or raw["status"] != "completed"
                or type(raw["response_version"]) is not int or raw["response_version"] != data.expected_version + 1):
            raise ValueError("Invalid response")
    except (ValueError, TypeError, KeyError):
        raise HTTPException(502, "Assessment submission could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"assignment_id": str(assignment_id), "status": "completed", "response_version": raw["response_version"]}


# Interview records are separate from assessments, hiring stages and shortlist
# snapshots. Scheduling is local metadata, not a calendar invitation or meeting.
def require_interview_mode():
    require_isolated_recruiter_assessment_access()
    if os.getenv("INTERVIEW_DEV_ENABLED") != "true":
        raise HTTPException(503, "Interview functionality is unavailable.")


def require_interview_hunt(kind):
    if kind == "hunt" and os.getenv("HUNT_ENABLED") != "true":
        raise HTTPException(503, "HUNT functionality is unavailable.")


def interview_rpc(name, client_id, job_id, user, extra=None):
    require_interview_mode()
    _, token = require_owned_application_job(client_id, job_id, user)
    return cloud("POST", "/rest/v1/rpc/" + name, token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), **(extra or {})})


def validate_interview_record(raw, owner, *, expected_id=None, candidate_kind=None, candidate_id=None):
    try:
        record = InterviewRecord.model_validate(raw)
        if (record.created_by != UUID(str(owner)) or record.updated_by != UUID(str(owner))
                or record.framework_approved_by != UUID(str(owner))
                or (expected_id is not None and record.id != expected_id)
                or (candidate_kind is not None and record.candidate_kind != candidate_kind)
                or (candidate_id is not None and record.candidate_id != candidate_id)):
            raise ValueError("Invalid interview scope.")
        require_interview_hunt(record.candidate_kind)
        return record
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Interview record could not be confirmed.") from None


@app.get("/clients/{client_id}/jobs/{job_id}/interviews/integrations")
def interview_integration_capabilities(client_id: UUID, job_id: UUID, response: Response, user=Depends(identity)):
    require_interview_mode()
    require_owned_application_job(client_id, job_id, user)
    response.headers["Cache-Control"] = "no-store"
    return integration_capabilities()


@app.post("/clients/{client_id}/jobs/{job_id}/interviews")
def create_interview(client_id: UUID, job_id: UUID, data: InterviewCreate, response: Response, user=Depends(identity)):
    require_interview_hunt(data.candidate_kind)
    values = data.model_dump(mode="json")
    raw = interview_rpc("create_interview", client_id, job_id, user, {
        "p_interview_id": values["interview_id"], "p_candidate_kind": values["candidate_kind"],
        "p_candidate_id": values["candidate_id"], "p_expected_competency_revision": data.expected_framework_revision,
        "p_scheduled_at": values["scheduled_at"], "p_duration_minutes": data.duration_minutes,
        "p_interviewer_name": data.interviewer_name, "p_questions": values["questions"]})
    record = validate_interview_record(raw, user[0], expected_id=data.interview_id,
                                       candidate_kind=data.candidate_kind, candidate_id=data.candidate_id)
    # An identical create retry can return a newer current version after later
    # edits. The RPC binds the request to the original create payload; immutable
    # guide fields still have to match here.
    initial_mismatch = (record.revision == 1 and (record.status != "scheduled" or record.scheduled_at != data.scheduled_at
                        or record.duration_minutes != data.duration_minutes or record.interviewer_name != data.interviewer_name
                        or record.notes != "" or record.answers or record.evaluations))
    if (record.framework_revision != data.expected_framework_revision or record.questions != data.questions or initial_mismatch):
        raise HTTPException(502, "Interview creation could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return record


@app.get("/clients/{client_id}/jobs/{job_id}/interviews")
def list_interviews(client_id: UUID, job_id: UUID, response: Response,
                    candidate_kind: Literal["apply", "hunt"], candidate_id: UUID,
                    offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    require_interview_hunt(candidate_kind)
    raw = interview_rpc("list_interviews", client_id, job_id, user, {
        "p_candidate_kind": candidate_kind, "p_candidate_id": str(candidate_id), "p_offset": offset})
    if (not isinstance(raw, dict) or set(raw) != {"interviews", "has_more"}
            or not isinstance(raw["interviews"], list) or len(raw["interviews"]) > 25 or type(raw["has_more"]) is not bool):
        raise HTTPException(502, "Interview list could not be confirmed.")
    records = [validate_interview_record(value, user[0], candidate_kind=candidate_kind, candidate_id=candidate_id)
               for value in raw["interviews"]]
    if len({record.id for record in records}) != len(records):
        raise HTTPException(502, "Interview list could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"interviews": records, "has_more": raw["has_more"]}


def get_validated_interview(client_id, job_id, interview_id, user):
    raw = interview_rpc("get_interview", client_id, job_id, user, {"p_interview_id": str(interview_id)})
    return validate_interview_record(raw, user[0], expected_id=interview_id)


@app.get("/clients/{client_id}/jobs/{job_id}/interviews/{interview_id}")
def get_interview(client_id: UUID, job_id: UUID, interview_id: UUID, response: Response, user=Depends(identity)):
    record = get_validated_interview(client_id, job_id, interview_id, user)
    response.headers["Cache-Control"] = "no-store"
    return record


@app.post("/clients/{client_id}/jobs/{job_id}/interviews/{interview_id}/update")
def update_interview(client_id: UUID, job_id: UUID, interview_id: UUID, data: InterviewUpdate, response: Response, user=Depends(identity)):
    # Check HUNT's runtime gate before making the mutation; candidate source is
    # immutable. Do not reject an old revision here: the database handles
    # idempotent retries before reporting stale changes.
    before = get_validated_interview(client_id, job_id, interview_id, user)
    guide_ids = {q.id for q in before.questions}
    names = {c.name for c in before.framework.competencies}
    if any(a.question_id not in guide_ids for a in data.answers) or any(e.competency_name not in names for e in data.evaluations):
        raise HTTPException(422, "Answers and evaluations must belong to the captured interview guide.")
    values = data.model_dump(mode="json")
    raw = interview_rpc("update_interview", client_id, job_id, user, {
        "p_interview_id": str(interview_id), "p_expected_revision": data.expected_revision,
        "p_request_id": values["request_id"], "p_status": data.status, "p_scheduled_at": values["scheduled_at"],
        "p_duration_minutes": data.duration_minutes, "p_interviewer_name": data.interviewer_name,
        "p_notes": data.notes, "p_answers": values["answers"], "p_evaluations": values["evaluations"]})
    record = validate_interview_record(raw, user[0], expected_id=interview_id,
                                       candidate_kind=before.candidate_kind, candidate_id=before.candidate_id)
    if (record.revision != data.expected_revision + 1 or record.status != data.status
            or record.scheduled_at != data.scheduled_at or record.duration_minutes != data.duration_minutes
            or record.interviewer_name != data.interviewer_name or record.notes != data.notes
            or record.answers != data.answers or record.evaluations != data.evaluations
            or record.framework != before.framework or record.framework_revision != before.framework_revision
            or record.framework_approved_at != before.framework_approved_at or record.framework_approved_by != before.framework_approved_by
            or record.questions != before.questions or record.created_by != before.created_by or record.created_at != before.created_at):
        raise HTTPException(502, "Interview update could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return record


@app.get("/clients/{client_id}/jobs/{job_id}/interviews/{interview_id}/history")
def get_interview_history(client_id: UUID, job_id: UUID, interview_id: UUID, response: Response,
                          offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    raw = interview_rpc("get_interview_history", client_id, job_id, user,
                        {"p_interview_id": str(interview_id), "p_offset": offset})
    if (not isinstance(raw, dict) or set(raw) != {"interview", "versions", "has_more"}
            or not isinstance(raw["versions"], list) or len(raw["versions"]) > 25 or type(raw["has_more"]) is not bool):
        raise HTTPException(502, "Interview history could not be confirmed.")
    current = validate_interview_record(raw["interview"], user[0], expected_id=interview_id)
    versions = []
    try:
        for entry in raw["versions"]:
            if not isinstance(entry, dict) or set(entry) != {"revision", "action", "actor_id", "created_at", "record"}:
                raise ValueError("Invalid history entry.")
            revision = entry["revision"]
            if type(revision) is not int or not 1 <= revision <= current.revision or entry["action"] not in ("created", "updated"):
                raise ValueError("Invalid history revision.")
            if UUID(entry["actor_id"]) != UUID(str(user[0])):
                raise ValueError("Invalid history actor.")
            timestamp = datetime.fromisoformat(entry["created_at"].replace("Z", "+00:00"))
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError("Invalid history timestamp.")
            old = validate_interview_record(entry["record"], user[0], expected_id=interview_id,
                                            candidate_kind=current.candidate_kind, candidate_id=current.candidate_id)
            if (old.revision != revision or old.framework_revision != current.framework_revision or old.framework != current.framework
                    or old.framework_approved_at != current.framework_approved_at or old.framework_approved_by != current.framework_approved_by
                    or old.questions != current.questions or old.created_at != current.created_at or old.created_by != current.created_by):
                raise ValueError("Interview history differs from captured guide.")
            versions.append({"revision": revision, "action": entry["action"], "actor_id": str(UUID(entry["actor_id"])),
                             "created_at": entry["created_at"], "record": old})
        if any(versions[i]["revision"] <= versions[i + 1]["revision"] for i in range(len(versions) - 1)):
            raise ValueError("Invalid interview history order.")
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(502, "Interview history could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"interview": current, "versions": versions, "has_more": raw["has_more"]}


# A shortlist is assembled only by owner/session-checked database functions.
# The browser supplies candidate IDs and notes, never scores or evidence.
def shortlist_rpc(name, client_id, job_id, user, extra=None):
    _, token = require_owned_application_job(client_id, job_id, user)
    return cloud("POST", "/rest/v1/rpc/" + name, token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), **(extra or {})})


def shortlist_hunt_guard(items):
    if any(item.kind == "hunt" for item in items):
        if os.getenv("HUNT_ENABLED") != "true":
            raise HTTPException(503, "HUNT shortlist functionality is unavailable.")
        require_isolated_recruiter_assessment_access()


def validate_shortlist_draft(raw):
    try:
        draft = ShortlistDraft.model_validate(raw)
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Invalid shortlist service response.") from None
    shortlist_hunt_guard(draft.items)
    return draft


def validate_shortlist_release(raw, client_id, job_id, owner, version=None):
    try:
        release = ShortlistRelease.model_validate(raw)
        if (release.client_id != client_id or release.job_id != job_id or release.released_by != UUID(str(owner)) or
                (version is not None and release.version != version)):
            raise ValueError("Invalid shortlist scope.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Invalid shortlist service response.") from None
    shortlist_hunt_guard(release.items)
    for item in release.items:
        if "interviews" in item.model_fields_set:
            require_interview_mode()
            require_interview_hunt(item.kind)
        if "psychometric" in item.model_fields_set:
            require_psychometric_mode()
            require_psychometric_hunt(item.kind)
    return release


class ShortlistReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=1, le=2147483647)
    release: ShortlistRelease


class ShortlistSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(strict=True, ge=1, le=2147483647)
    release_id: UUID
    released_at: AwareDatetime
    released_by: UUID
    draft_revision: int = Field(strict=True, ge=1, le=2147483647)


class ShortlistReleaseList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    releases: list[ShortlistSummary] = Field(max_length=25)
    has_more: bool = Field(strict=True)


class ShortlistEventCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["apply", "hunt"]
    id: UUID


class ShortlistEventDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    added: list[ShortlistEventCandidate] = Field(max_length=25)
    removed: list[ShortlistEventCandidate] = Field(max_length=25)
    item_notes_changed: list[ShortlistEventCandidate] = Field(max_length=25)
    shortlist_note_changed: bool = Field(strict=True)


class ShortlistCancellationDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)


class ShortlistReleaseDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShortlistEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(strict=True, ge=1, le=9007199254740991)
    action: Literal["draft_saved", "released", "release_cancelled"]
    actor_id: UUID
    created_at: AwareDatetime
    revision: int = Field(strict=True, ge=1, le=2147483647)
    version: int | None = Field(ge=1, le=2147483647, strict=True)
    details: ShortlistEventDetails | ShortlistCancellationDetails | ShortlistReleaseDetails

    @model_validator(mode="after")
    def validate_event_details(self):
        if self.action == "draft_saved":
            if self.version is not None or not isinstance(self.details, ShortlistEventDetails):
                raise ValueError("Invalid draft event.")
        elif self.action == "released":
            if self.version is None or not isinstance(self.details, ShortlistReleaseDetails):
                raise ValueError("Invalid release event.")
        elif self.version is not None or not isinstance(self.details, ShortlistCancellationDetails):
            raise ValueError("Invalid cancellation event.")
        return self


class ShortlistHistory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[ShortlistEvent] = Field(max_length=50)
    has_more: bool = Field(strict=True)


@app.get("/clients/{client_id}/jobs/{job_id}/shortlist/draft")
def read_shortlist_draft(client_id: UUID, job_id: UUID, response: Response, user=Depends(identity)):
    draft = validate_shortlist_draft(shortlist_rpc("get_shortlist_draft", client_id, job_id, user))
    response.headers["Cache-Control"] = "no-store"
    return draft


@app.put("/clients/{client_id}/jobs/{job_id}/shortlist/draft")
def save_shortlist_draft(client_id: UUID, job_id: UUID, data: ShortlistSave, response: Response, user=Depends(identity)):
    shortlist_hunt_guard(data.items)
    # Enforce the runtime gate on the existing draft too: an APPLY-only
    # replacement must not overwrite HUNT data while HUNT is disabled. The
    # database checks the same expected revision under lock during the write.
    existing = validate_shortlist_draft(shortlist_rpc("get_shortlist_draft", client_id, job_id, user))
    if existing.revision != data.expected_revision:
        raise HTTPException(409, "Shortlist changed. Reload before saving.")
    # The RPC takes only explicit inputs; labels, evidence and scores are server-derived.
    raw = shortlist_rpc("save_shortlist_draft", client_id, job_id, user, {
        "p_expected_revision": data.expected_revision, "p_note": data.note,
        "p_items": [item.model_dump(mode="json") for item in data.items]})
    draft = validate_shortlist_draft(raw)
    if (draft.revision != data.expected_revision + 1 or draft.note != data.note or
        [(x.kind, x.id, x.note) for x in draft.items] != [(x.kind, x.id, x.note) for x in data.items]):
        raise HTTPException(502, "Shortlist save could not be confirmed. Reload before retrying.")
    response.headers["Cache-Control"] = "no-store"
    return draft


class ShortlistReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)


class ShortlistReviewedReleaseInput(ShortlistReviewInput):
    request_id: UUID
    fingerprint: list[dict] = Field(max_length=25)

    @field_validator("fingerprint")
    @classmethod
    def bound_fingerprint(cls, value):
        if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 100000:
            raise ValueError("Review is too large.")
        return value


def _shortlist_review_preview(client_id, job_id, expected_revision, user):
    # The service RPC returns private template specs and responses solely into
    # backend memory. They never enter the response, logs, snapshots or exports.
    require_isolated_recruiter_assessment_access()
    draft = validate_shortlist_draft(shortlist_rpc("get_shortlist_draft", client_id, job_id, user))
    if draft.revision != expected_revision or not draft.items:
        raise HTTPException(409, "Shortlist changed; review and save again.")
    actor, token = user
    session = verified_assessment_session_id(actor, token)
    raw = assessment_service_rpc("shortlist_capture_preflight", {
        "p_client_id": str(client_id), "p_job_id": str(job_id), "p_actor_id": str(actor),
        "p_session_id": str(session), "p_expected_revision": expected_revision})
    try:
        if (not isinstance(raw, dict) or set(raw) != {"items", "fingerprint", "revision"}
                or raw["revision"] != expected_revision or not isinstance(raw["items"], list)
                or not isinstance(raw["fingerprint"], list) or len(raw["items"]) != len(draft.items)
                or len(raw["fingerprint"]) != len(draft.items)
                or len(json.dumps(raw["fingerprint"], allow_nan=False).encode("utf-8")) > 100000):
            raise ValueError("Invalid capture response.")
        items = []
        fingerprints = []
        for source, saved, fingerprint in zip(raw["items"], draft.items, raw["fingerprint"]):
            if (not isinstance(source, dict) or set(source) != {"kind", "id", "label", "note", "assessment", "interviews", "psychometric"}
                    or source["kind"] != saved.kind or UUID(str(source["id"])) != saved.id
                    or not isinstance(fingerprint, dict) or fingerprint.get("kind") != saved.kind
                    or UUID(str(fingerprint.get("id"))) != saved.id):
                raise ValueError("Invalid capture scope.")
            if source["label"] != saved.label or source["note"] != saved.note:
                raise HTTPException(409, "Candidate records changed; review again.")
            item = {"kind": saved.kind, "id": str(saved.id), "label": saved.label, "note": saved.note,
                    "assessment": source["assessment"]}
            if source["interviews"] is not None:
                require_interview_mode()
                require_interview_hunt(saved.kind)
                if not isinstance(source["interviews"], list) or len(source["interviews"]) > 25:
                    raise ValueError("Invalid interview capture.")
                item["interviews"] = [validate_interview_capture(value, owner_id=actor, candidate_kind=saved.kind,
                    candidate_id=saved.id).model_dump(mode="json") for value in source["interviews"]]
            if source["psychometric"] is not None:
                require_psychometric_mode()
                require_psychometric_hunt(saved.kind)
                if not isinstance(source["psychometric"], list) or len(source["psychometric"]) > 25:
                    raise ValueError("Invalid psychometric capture.")
                item["psychometric"] = [validate_private_psychometric_version(value, client_id=client_id,
                    job_id=job_id, owner_id=actor, candidate_kind=saved.kind, candidate_id=saved.id)
                    for value in source["psychometric"]]
            captured_item = ReleaseItem.model_validate(item)
            items.append(captured_item)
            fingerprints.append(validate_capture_binding(fingerprint, captured_item, client_id=client_id,
                job_id=job_id, owner_id=actor))
        # This synthetic header deliberately uses maximal-length numeric/time
        # fields for conservative offline export checks. A final metadata-only
        # boundary can still change PDF pagination; export may report an error.
        preview = ShortlistRelease.model_validate({"client_id": client_id, "job_id": job_id,
            "version": 2147483647, "release_id": str(uuid4()), "released_at": "9999-12-31T23:59:59.999999Z",
            "released_by": str(actor), "draft_revision": expected_revision, "note": draft.note, "items": items})
        if not _shortlist_export_capacity.acquire(blocking=False):
            raise HTTPException(429, "Shortlist export capacity is busy. Try again later.")
        try:
            export_pdf(preview)
            export_xlsx(preview)
        finally:
            _shortlist_export_capacity.release()
    except ExportError as exc:
        raise HTTPException(exc.status, "Shortlist preview cannot be exported in both formats. Review the selected content.") from None
    except (ValidationError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(502, "Shortlist review could not be confirmed.") from None
    return {"revision": expected_revision, "items": [x.model_dump(mode="json") for x in items],
            "fingerprint": fingerprints}, session


@app.get("/clients/{client_id}/jobs/{job_id}/shortlist/capabilities")
def shortlist_capture_capabilities(client_id: UUID, job_id: UUID, response: Response, user=Depends(identity)):
    # A coarse owner/session-scoped gate read does not inspect candidates or
    # reveal whether any protected records exist. 503 is never treated as a
    # signal that the caller may silently choose the legacy path.
    value = shortlist_rpc("shortlist_capture_capabilities", client_id, job_id, user)
    if (not isinstance(value, dict) or set(value) not in (
            {"interview_enabled", "psychometric_enabled"},
            {"interview_enabled", "psychometric_enabled", "guarded_unavailable"})
            or type(value["interview_enabled"]) is not bool or type(value["psychometric_enabled"]) is not bool):
        raise HTTPException(502, "Shortlist capabilities could not be confirmed.")
    if "guarded_unavailable" in value:
        if value["guarded_unavailable"] is not True or not (value["interview_enabled"] or value["psychometric_enabled"]):
            raise HTTPException(502, "Shortlist capabilities could not be confirmed.")
        mode = "unavailable"
    elif not value["interview_enabled"] and not value["psychometric_enabled"]:
        mode = "legacy"
    else:
        try:
            require_isolated_recruiter_assessment_access()
            if value["interview_enabled"]:
                require_interview_mode()
            if value["psychometric_enabled"]:
                require_psychometric_mode()
            candidate_service_headers()
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            mode = "unavailable"
        else:
            mode = "enhanced"
    response.headers["Cache-Control"] = "no-store"
    return {"review_mode": mode}


@app.post("/clients/{client_id}/jobs/{job_id}/shortlist/review")
def review_shortlist_capture(client_id: UUID, job_id: UUID, data: ShortlistReviewInput,
                             response: Response, user=Depends(identity)):
    result, _ = _shortlist_review_preview(client_id, job_id, data.expected_revision, user)
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/shortlist/releases/reviewed")
def release_reviewed_shortlist(client_id: UUID, job_id: UUID, data: ShortlistReviewedReleaseInput,
                               response: Response, user=Depends(identity)):
    def committed_receipt():
        # Each lookup repeats the signed owner/session-scoped authorization.
        # It never fences an absent request or initiates another release.
        prior = shortlist_rpc("get_shortlist_request_result", client_id, job_id, user, {
            "p_expected_revision": data.expected_revision, "p_request_id": str(data.request_id)})
        if prior == {"state": "not_found"}:
            return None
        try:
            if (not isinstance(prior, dict) or prior.get("state") != "completed"
                    or set(prior) != {"state", "revision", "release", "fingerprint"}):
                raise ValueError("Invalid release state.")
            if (json.dumps(prior["fingerprint"], sort_keys=True, allow_nan=False, separators=(",", ":"))
                    != json.dumps(data.fingerprint, sort_keys=True, allow_nan=False, separators=(",", ":"))):
                raise HTTPException(409, "Review request differs from the released version.")
            receipt = ShortlistReceipt.model_validate({"revision": prior["revision"], "release": prior["release"]})
            saved = validate_shortlist_release(receipt.release.model_dump(mode="json"), client_id, job_id, user[0])
            if (saved.release_id != data.request_id or saved.draft_revision != data.expected_revision
                    or receipt.revision != data.expected_revision + 1):
                raise ValueError("Invalid release state.")
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(502, "Release status could not be confirmed.") from None
        return receipt

    # An exact same-ID retry returns the frozen release, even if live source
    # data has changed since it was committed.
    receipt = committed_receipt()
    if receipt is not None:
        response.headers["Cache-Control"] = "no-store"
        return receipt
    preview, session = _shortlist_review_preview(client_id, job_id, data.expected_revision, user)
    if (json.dumps(preview["fingerprint"], sort_keys=True, allow_nan=False, separators=(",", ":"))
            != json.dumps(data.fingerprint, sort_keys=True, allow_nan=False, separators=(",", ":"))):
        raise HTTPException(409, "Candidate records changed; review again.")
    actor, _ = user
    attestation = assessment_service_rpc("shortlist_attest_capture", {
        "p_client_id": str(client_id), "p_job_id": str(job_id), "p_actor_id": str(actor),
        "p_session_id": str(session), "p_request_id": str(data.request_id),
        "p_expected_revision": data.expected_revision, "p_fingerprint": preview["fingerprint"]})
    if attestation != {"request_id": str(data.request_id), "revision": data.expected_revision}:
        raise HTTPException(502, "Shortlist review could not be confirmed.")
    # The DB checks the attestation and all source versions again while holding
    # candidate locks, before it atomically writes a release and audit event.
    try:
        receipt = release_shortlist(client_id, job_id, ShortlistReleaseInput(expected_revision=data.expected_revision,
            request_id=data.request_id), response, user)
        if ([item.model_dump(mode="json") for item in receipt.release.items] != preview["items"]):
            raise HTTPException(502, "Released shortlist could not be confirmed. Reconcile this request before retrying.")
    except HTTPException as exc:
        if exc.status_code not in (502, 503):
            raise
        # The write may have committed even if its response was lost or invalid.
        # Return success only for a fresh, authorized same-request lookup whose
        # frozen fingerprint AND contents exactly match the reviewed preview.
        receipt = committed_receipt()
        if receipt is None or [item.model_dump(mode="json") for item in receipt.release.items] != preview["items"]:
            raise exc
        response.headers["Cache-Control"] = "no-store"
    return receipt


@app.post("/clients/{client_id}/jobs/{job_id}/shortlist/releases")
def release_shortlist(client_id: UUID, job_id: UUID, data: ShortlistReleaseInput, response: Response, user=Depends(identity)):
    # Check local HUNT restrictions before invoking the write. The expected
    # revision prevents any candidate-list change between this read and write.
    validate_shortlist_draft(shortlist_rpc("get_shortlist_draft", client_id, job_id, user))
    raw = shortlist_rpc("release_shortlist", client_id, job_id, user, {
        "p_expected_revision": data.expected_revision, "p_request_id": str(data.request_id)})
    try:
        receipt = ShortlistReceipt.model_validate(raw)
        release = validate_shortlist_release(receipt.release.model_dump(mode="json"), client_id, job_id, user[0])
        if (release.release_id != data.request_id or release.draft_revision != data.expected_revision or
                receipt.revision != data.expected_revision + 1):
            raise ValueError("Invalid release revision.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Shortlist release could not be confirmed. Reload before retrying.") from None
    response.headers["Cache-Control"] = "no-store"
    return receipt


@app.post("/clients/{client_id}/jobs/{job_id}/shortlist/releases/reconcile")
def reconcile_shortlist_release(client_id: UUID, job_id: UUID, data: ShortlistReleaseInput, response: Response, user=Depends(identity)):
    validate_shortlist_draft(shortlist_rpc("get_shortlist_draft", client_id, job_id, user))
    raw = shortlist_rpc("reconcile_shortlist_release", client_id, job_id, user, {
        "p_expected_revision": data.expected_revision, "p_request_id": str(data.request_id)})
    if not isinstance(raw, dict):
        raise HTTPException(502, "Release status could not be confirmed.")
    if raw == {"state": "cancelled"}:
        response.headers["Cache-Control"] = "no-store"
        return raw
    try:
        if set(raw) != {"state", "revision", "release"} or raw["state"] != "completed":
            raise ValueError("Invalid reconciliation response.")
        receipt = ShortlistReceipt.model_validate({"revision": raw["revision"], "release": raw["release"]})
        release = validate_shortlist_release(receipt.release.model_dump(mode="json"), client_id, job_id, user[0])
        if (release.release_id != data.request_id or release.draft_revision != data.expected_revision or
                receipt.revision != data.expected_revision + 1):
            raise ValueError("Invalid release revision.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Release status could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"state": "completed", "revision": receipt.revision, "release": receipt.release}


@app.get("/clients/{client_id}/jobs/{job_id}/shortlist/releases")
def list_shortlist_releases(client_id: UUID, job_id: UUID, response: Response,
                            offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    raw = shortlist_rpc("list_shortlist_releases", client_id, job_id, user, {"p_offset": offset})
    try:
        result = ShortlistReleaseList.model_validate(raw)
        if (len({x.version for x in result.releases}) != len(result.releases) or
                any(x.released_by != UUID(str(user[0])) for x in result.releases)):
            raise ValueError("Duplicate version.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Invalid shortlist service response.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/clients/{client_id}/jobs/{job_id}/shortlist/history")
def list_shortlist_history(client_id: UUID, job_id: UUID, response: Response,
                           offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    raw = shortlist_rpc("get_shortlist_history", client_id, job_id, user, {"p_offset": offset})
    try:
        result = ShortlistHistory.model_validate(raw)
        if any(x.actor_id != UUID(str(user[0])) for x in result.events):
            raise ValueError("Invalid shortlist actor.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Invalid shortlist service response.") from None
    for event in result.events:
        if isinstance(event.details, ShortlistEventDetails):
            shortlist_hunt_guard(event.details.added + event.details.removed + event.details.item_notes_changed)
    response.headers["Cache-Control"] = "no-store"
    return result


def read_shortlist_release(client_id, job_id, version, user):
    raw = shortlist_rpc("get_shortlist_release", client_id, job_id, user, {"p_version": version})
    return validate_shortlist_release(raw, client_id, job_id, user[0], version)


@app.get("/clients/{client_id}/jobs/{job_id}/shortlist/releases/{version}")
def get_shortlist_release(client_id: UUID, job_id: UUID, version: int, response: Response, user=Depends(identity)):
    if not 1 <= version <= 2147483647:
        raise HTTPException(422, "Invalid shortlist version.")
    result = read_shortlist_release(client_id, job_id, version, user)
    response.headers["Cache-Control"] = "no-store"
    return result


_shortlist_export_capacity = threading.BoundedSemaphore(2)


@app.get("/clients/{client_id}/jobs/{job_id}/shortlist/releases/{version}/export")
def export_shortlist_release(client_id: UUID, job_id: UUID, version: int, format: Literal["pdf", "xlsx"], user=Depends(identity)):
    if not 1 <= version <= 2147483647:
        raise HTTPException(422, "Invalid shortlist version.")
    if not _shortlist_export_capacity.acquire(blocking=False):
        raise HTTPException(429, "Shortlist export capacity is busy. Try again later.", headers={"Cache-Control": "no-store"})
    try:
        snapshot = read_shortlist_release(client_id, job_id, version, user)
        try:
            data = export_pdf(snapshot) if format == "pdf" else export_xlsx(snapshot)
        except ExportError as exc:
            raise HTTPException(exc.status, str(exc)) from None
    finally:
        _shortlist_export_capacity.release()
    mime = "application/pdf" if format == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content=data, media_type=mime, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                    "Content-Disposition": f'attachment; filename="shortlist-v{version}.{format}"'})

class Signup(Login):
    email: str = Field(max_length=320, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=15, max_length=1024)


@app.post("/signup", status_code=202)
def sign_up(data: Signup, request: Request):
    if LOCAL:
        raise HTTPException(503, "Signup requires Supabase mode.")

    enforce_auth_action_limit(request, "signup")

    try:
        result = httpx.post(
            f"{BASE}/auth/v1/signup",
            headers={"apikey": KEY},
            params={"redirect_to": f"{ORIGIN}/auth/callback" if auth_email.callback_enabled() else f"{ORIGIN}/login"},
            json=data.model_dump(),
            timeout=10,
            follow_redirects=False,
        )
    except httpx.RequestError:
        raise HTTPException(503, "Could not reach Supabase.")

    if result.status_code == 429:
        raise HTTPException(429, "Too many attempts. Try again later.")
    if result.status_code in (400, 422):
        try:
            code = result.json().get("error_code")
        except (ValueError, AttributeError):
            code = None
        if code not in ("user_already_exists", "email_exists"):
            raise HTTPException(422, "Supabase declined the signup request.")
    elif not result.is_success:
        raise HTTPException(502, "Check the test project's Auth settings.")

    return {"status": "accepted"}

# HUNT uses the same authenticated owner and active-session boundary as APPLY.
# Source titles are unverified provider metadata, never assessment evidence.
HuntStage = Literal["Hunted", "Under Review", "Interview", "Shortlist", "Offer", "Hired", "Rejected"]


class HuntCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    job_id: UUID
    source_url: str = Field(max_length=150)
    source_title: str = Field(min_length=1, max_length=200)
    source_provider: Literal["recruiter_submitted"]
    status: HuntStage
    linked_application_id: UUID | None
    link_revision: int = Field(strict=True, ge=0, le=9007199254740991)
    created_by: UUID
    created_at: AwareDatetime

    @field_validator("source_url")
    @classmethod
    def valid_url(cls, value):
        if normalize_profile_url(value) != value:
            raise ValueError("Invalid source URL.")
        return value

    @field_validator("source_title")
    @classmethod
    def valid_title(cls, value):
        if not valid_source_title(value):
            raise ValueError("Invalid source title.")
        return value


class HuntSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_url: str = Field(max_length=150)
    source_title: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_profile(self):
        if normalize_profile_url(self.source_url) != self.source_url or not valid_source_title(self.source_title):
            raise ValueError("Invalid public profile.")
        return self


class HuntImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    items: list[HuntSelection] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_profiles(self):
        if (len({item.source_url for item in self.items}) != len(self.items)
                or any(item.source_title[0] in "=+-@" for item in self.items)):
            raise ValueError("Invalid or duplicate profiles.")
        return self


class HuntImportReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    created: StrictInt = Field(ge=0, le=50)
    duplicates: StrictInt = Field(ge=0, le=50)


class HuntImportHistoryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    actor_id: UUID
    created_count: StrictInt = Field(ge=0, le=50)
    duplicate_count: StrictInt = Field(ge=0, le=50)
    created_at: AwareDatetime


class HuntImportAuditItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: UUID
    created: StrictBool


class HuntRecoveryItem(HuntSelection):
    ordinal: StrictInt = Field(ge=1, le=50)
    status: Literal["pending", "processing", "successful", "duplicate", "failed"]
    candidate_id: UUID | None
    attempt: StrictInt = Field(ge=0, le=100)
    error_code: Literal["invalid_profile"] | None

    @model_validator(mode="after")
    def check_state(self):
        if (self.status in ("successful", "duplicate")) != (self.candidate_id is not None) or (self.status == "failed") != (self.error_code is not None):
            raise ValueError("Invalid recovery state.")
        return self


class HuntRecoveryBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    created_at: AwareDatetime
    items: list[HuntRecoveryItem] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_items(self):
        if [item.ordinal for item in self.items] != list(range(1, len(self.items)+1)) or len({item.source_url for item in self.items}) != len(self.items):
            raise ValueError("Invalid recovery items.")
        return self


class HuntRecoveryProcess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_attempt: StrictInt = Field(ge=0, le=100)
    operation_id: UUID


class HuntStageChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_stage: HuntStage
    new_stage: HuntStage
    reason: ReviewReason

    @field_validator("reason", mode="before")
    @classmethod
    def visible_reason(cls, value):
        if isinstance(value, str) and any(unicodedata.category(c) in ("Cc", "Cf") for c in value):
            raise ValueError("Reason must not contain invisible control characters.")
        return value


class HuntLinkChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_application_id: UUID | None
    expected_link_revision: int = Field(strict=True, ge=0, le=9007199254740991)
    application_id: UUID | None
    confirmed_same_person: bool = Field(default=False, strict=True)
    reason: ReviewReason

    @field_validator("reason", mode="before")
    @classmethod
    def visible_reason(cls, value):
        if isinstance(value, str) and any(unicodedata.category(c) in ("Cc", "Cf") for c in value):
            raise ValueError("Reason must not contain invisible control characters.")
        return value

    @model_validator(mode="after")
    def confirmed_link(self):
        if self.application_id is not None and not self.confirmed_same_person:
            raise ValueError("Confirm that the profile and application belong to the same person.")
        return self


class HuntEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(strict=True, ge=1, le=9007199254740991)
    action: Literal["stage", "link_application"]
    previous_value: str | None
    updated_value: str | None
    reason: ReviewReason
    actor_id: UUID
    created_at: AwareDatetime

    @model_validator(mode="after")
    def valid_values(self):
        if self.action == "stage":
            stages = {"Hunted", "Under Review", "Interview", "Shortlist", "Offer", "Hired", "Rejected"}
            if self.previous_value not in stages or self.updated_value not in stages:
                raise ValueError("Invalid stage history.")
        else:
            for value in (self.previous_value, self.updated_value):
                if value is not None:
                    UUID(value)
        return self


class HuntList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidates: list[HuntCandidate] = Field(max_length=25)
    has_more: bool = Field(strict=True)


class HuntHistory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[HuntEvent] = Field(max_length=50)
    has_more: bool = Field(strict=True)


class _HuntSearchRateLimiter(_AIGenerationRateLimiter):
    OPERATIONS = frozenset(("hunt",))
    OPERATION_LIMIT = 5
    COMBINED_LIMIT = 5


_hunt_search_rate_limiter = _HuntSearchRateLimiter()


class _HuntProviderDispatchLimiter:
    """Per-process aggregate quota and in-flight bound; not a distributed spend budget."""
    WINDOW = 60
    LIMIT = 30
    MAX_IN_FLIGHT = 4

    def __init__(self, clock=None):
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._history = collections.deque()
        self._in_flight = 0

    def acquire(self):
        with self._lock:
            now = self._clock()
            while self._history and self._history[0] <= now - self.WINDOW:
                self._history.popleft()
            if len(self._history) >= self.LIMIT:
                return max(1, math.ceil(self._history[0] + self.WINDOW - now))
            if self._in_flight >= self.MAX_IN_FLIGHT:
                return 1
            self._history.append(now)
            self._in_flight += 1
            return 0

    def release(self):
        with self._lock:
            self._in_flight -= 1


_hunt_provider_dispatch_limiter = _HuntProviderDispatchLimiter()
_assessment_dispatch_limiter = _HuntProviderDispatchLimiter()


def require_hunt_job(client_id, job_id, user):
    if LOCAL or os.getenv("HUNT_ENABLED") != "true":
        raise HTTPException(503, "HUNT is unavailable.")
    client_access(client_id, user)
    owner, token = user
    rows_ = cloud("GET", "/rest/v1/talent_roles", token, params={
        "select": "id,client_id,owner_id,status", "id": f"eq.{job_id}",
        "client_id": f"eq.{client_id}", "owner_id": f"eq.{owner}", "limit": "1"})
    if rows_ == []:
        raise HTTPException(404, "Requisition unavailable.")
    if not isinstance(rows_, list) or len(rows_) != 1 or not isinstance(rows_[0], dict):
        raise HTTPException(502, "Invalid requisition response.")
    role = rows_[0]
    if role.get("id") != str(job_id) or role.get("client_id") != str(client_id) or role.get("owner_id") != str(owner):
        raise HTTPException(404, "Requisition unavailable.")
    if role.get("status") != "Active":
        raise HTTPException(409, "Activate the requisition first.")
    return token


def hunt_rpc(name, client_id, job_id, user, extra):
    token = require_hunt_job(client_id, job_id, user)
    return cloud("POST", "/rest/v1/rpc/" + name, token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), **extra})


def validate_hunt_candidate(value, job_id, owner):
    result = HuntCandidate.model_validate(value)
    if result.job_id != job_id or str(result.created_by) != str(owner):
        raise ValueError("Candidate metadata mismatch.")
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/search")
def hunt_search(client_id: UUID, job_id: UUID, data: HuntSearchInput, response: Response, user=Depends(identity)):
    token = require_hunt_job(client_id, job_id, user)
    retry = _hunt_search_rate_limiter.retry_after(user[0], "hunt")
    if retry:
        raise HTTPException(429, "Too many searches. Try again later.", headers={"Retry-After": str(retry), "Cache-Control": "no-store"})
    retry = _hunt_provider_dispatch_limiter.acquire()
    if retry:
        raise HTTPException(429, "Search capacity is temporarily unavailable.", headers={"Retry-After": str(retry), "Cache-Control": "no-store"})
    try:
        try:
            retry = cloud("POST", "/rest/v1/rpc/consume_hunt_search_quota", token, json={
                "p_client_id": str(client_id), "p_job_id": str(job_id)})
        except HTTPException:
            raise HTTPException(503, "Candidate search is unavailable. Try again later.") from None
        if type(retry) is not int or not 0 <= retry <= 60:
            raise HTTPException(503, "Candidate search is unavailable. Try again later.")
        if retry:
            raise HTTPException(429, "Search capacity is temporarily unavailable.", headers={"Retry-After": str(retry), "Cache-Control": "no-store"})
        try:
            results = search_profiles(data)
        except HuntProviderError:
            raise HTTPException(503, "Candidate search is unavailable. Try again later.") from None
    finally:
        _hunt_provider_dispatch_limiter.release()
    response.headers["Cache-Control"] = "no-store"
    return {"results": results, "requested_limit": data.limit}


@app.get("/clients/{client_id}/jobs/{job_id}/hunt/candidates")
def hunt_list(client_id: UUID, job_id: UUID, response: Response, offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    raw = hunt_rpc("list_hunt_candidates", client_id, job_id, user, {"p_offset": offset})
    try:
        result = HuntList.model_validate(raw)
        for candidate in result.candidates:
            validate_hunt_candidate(candidate, job_id, user[0])
    except (ValidationError, ValueError):
        raise HTTPException(502, "Invalid candidate response.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/candidates")
def hunt_save(client_id: UUID, job_id: UUID, data: HuntSelection, response: Response, user=Depends(identity)):
    raw = hunt_rpc("save_hunt_candidate", client_id, job_id, user,
                   {"p_source_url": data.source_url, "p_source_title": data.source_title})
    try:
        if not isinstance(raw, dict) or set(raw) != {"candidate", "created"} or type(raw["created"]) is not bool:
            raise ValueError("Invalid save result.")
        candidate = validate_hunt_candidate(raw["candidate"], job_id, user[0])
        if candidate.source_url != data.source_url:
            raise ValueError("Candidate URL mismatch.")
    except (ValidationError, ValueError, KeyError):
        raise HTTPException(502, "Candidate save could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"candidate": candidate, "created": raw["created"]}


def require_hunt_import(client_id, job_id, user):
    if LOCAL or not isolated_import_enabled(BASE, ORIGIN):
        raise HTTPException(503, "Candidate import is unavailable.")
    return require_hunt_job(client_id, job_id, user)


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/import/preview")
async def hunt_import_preview(client_id: UUID, job_id: UUID, request: Request, response: Response,
                              kind: Literal["csv", "xlsx"], user=Depends(identity)):
    token = await run_in_threadpool(require_hunt_import, client_id, job_id, user)
    # Check the database gate and recruiter/job authorization before reading a file.
    access = await run_in_threadpool(cloud, "POST", "/rest/v1/rpc/list_hunt_import_history", token,
                                     json={"p_client_id": str(client_id), "p_job_id": str(job_id)})
    if not isinstance(access, dict) or not isinstance(access.get("events"), list):
        raise HTTPException(502, "Candidate import is unavailable.")
    if request.headers.get("content-type", "").lower().strip() != "application/octet-stream":
        raise HTTPException(415, "Send a CSV or XLSX file as binary data.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > HUNT_IMPORT_FILE_BYTES:
            raise HTTPException(413, "Import file is too large.")
        body.extend(chunk)
    try:
        items = await run_in_threadpool(preview_hunt_import, bytes(body), kind)
    except HuntImportError as exc:
        raise HTTPException(422, str(exc)) from None
    response.headers["Cache-Control"] = "no-store"
    return {"items": items}


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/import/commit")
def hunt_import_commit(client_id: UUID, job_id: UUID, data: HuntImportInput, response: Response, user=Depends(identity)):
    token = require_hunt_import(client_id, job_id, user)
    raw = cloud("POST", "/rest/v1/rpc/import_hunt_candidates", token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), "p_request_id": str(data.request_id),
        "p_items": [item.model_dump() for item in data.items]})
    try:
        receipt = HuntImportReceipt.model_validate(raw)
        if receipt.request_id != data.request_id or receipt.created + receipt.duplicates != len(data.items):
            raise ValueError("Invalid import receipt.")
    except (ValidationError, ValueError):
        raise HTTPException(502, "Import could not be confirmed; retry the same request.") from None
    response.headers["Cache-Control"] = "no-store"
    return receipt


@app.get("/clients/{client_id}/jobs/{job_id}/hunt/import/history")
def hunt_import_history(client_id: UUID, job_id: UUID, response: Response, user=Depends(identity)):
    token = require_hunt_import(client_id, job_id, user)
    raw = cloud("POST", "/rest/v1/rpc/list_hunt_import_history", token, json={"p_client_id": str(client_id), "p_job_id": str(job_id)})
    try:
        if not isinstance(raw, dict) or set(raw) != {"events"} or not isinstance(raw["events"], list) or len(raw["events"]) > 25:
            raise ValueError("Invalid import history.")
        events = [HuntImportHistoryEvent.model_validate(event) for event in raw["events"]]
        if any(str(event.actor_id) != str(user[0]) or not 1 <= event.created_count + event.duplicate_count <= 50 for event in events):
            raise ValueError("Invalid import history.")
    except (ValidationError, ValueError):
        raise HTTPException(502, "Import history unavailable.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"events": events}


@app.get("/clients/{client_id}/jobs/{job_id}/hunt/import/history/{request_id}/items")
def hunt_import_batch_items(client_id: UUID, job_id: UUID, request_id: UUID, response: Response, user=Depends(identity)):
    token = require_hunt_import(client_id, job_id, user)
    raw = cloud("POST", "/rest/v1/rpc/get_hunt_import_batch_items", token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), "p_request_id": str(request_id)})
    try:
        if not isinstance(raw, dict) or set(raw) != {"available", "items"} or type(raw["available"]) is not bool or not isinstance(raw["items"], list) or len(raw["items"]) > 50:
            raise ValueError("Invalid audit response.")
        items = [HuntImportAuditItem.model_validate(item) for item in raw["items"]]
        if bool(items) != raw["available"] or len({item.candidate_id for item in items}) != len(items):
            raise ValueError("Invalid audit response.")
    except (ValidationError, ValueError):
        raise HTTPException(502, "Import audit unavailable.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"available": raw["available"], "items": items}


def validate_hunt_recovery(raw, expected_id=None):
    try:
        result = HuntRecoveryBatch.model_validate(raw)
        if expected_id is not None and result.request_id != expected_id:
            raise ValueError("Invalid recovery request.")
        return result
    except (ValidationError, ValueError):
        raise HTTPException(502, "Import recovery unavailable.") from None


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/import/recovery")
def start_hunt_recovery(client_id: UUID, job_id: UUID, data: HuntImportInput, response: Response, user=Depends(identity)):
    token = require_hunt_import(client_id, job_id, user)
    raw = cloud("POST", "/rest/v1/rpc/start_hunt_recovery", token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), "p_request_id": str(data.request_id),
        "p_items": [item.model_dump() for item in data.items]})
    result = validate_hunt_recovery(raw, data.request_id)
    if [(i.source_url, i.source_title) for i in result.items] != [(i.source_url, i.source_title) for i in data.items]:
        raise HTTPException(502, "Import recovery unavailable.")
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/clients/{client_id}/jobs/{job_id}/hunt/import/recovery")
def list_hunt_recovery(client_id: UUID, job_id: UUID, response: Response, offset: int = Query(0, ge=0, le=100), user=Depends(identity)):
    token = require_hunt_import(client_id, job_id, user)
    raw = cloud("POST", "/rest/v1/rpc/list_hunt_recovery", token, json={"p_client_id": str(client_id), "p_job_id": str(job_id), "p_offset": offset})
    if not isinstance(raw, dict) or set(raw) != {"batches", "has_more"} or type(raw["has_more"]) is not bool or not isinstance(raw["batches"], list) or len(raw["batches"]) > 25:
        raise HTTPException(502, "Import recovery unavailable.")
    batches = [validate_hunt_recovery(batch) for batch in raw["batches"]]
    if len({batch.request_id for batch in batches}) != len(batches):
        raise HTTPException(502, "Import recovery unavailable.")
    response.headers["Cache-Control"] = "no-store"
    return {"batches": batches, "has_more": raw["has_more"]}


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/import/recovery/{request_id}/items/{ordinal}")
def process_hunt_recovery(client_id: UUID, job_id: UUID, request_id: UUID, ordinal: int, data: HuntRecoveryProcess, response: Response, user=Depends(identity)):
    if not 1 <= ordinal <= 50:
        raise HTTPException(422, "Invalid import item.")
    token = require_hunt_import(client_id, job_id, user)
    raw = cloud("POST", "/rest/v1/rpc/process_hunt_recovery_item", token, json={"p_client_id": str(client_id), "p_job_id": str(job_id),
        "p_request_id": str(request_id), "p_ordinal": ordinal, "p_expected_attempt": data.expected_attempt, "p_operation": str(data.operation_id)})
    result = validate_hunt_recovery(raw, request_id)
    if ordinal > len(result.items) or result.items[ordinal-1].attempt != data.expected_attempt + 1 or result.items[ordinal-1].status not in ("successful", "duplicate", "failed"):
        raise HTTPException(502, "Import recovery unavailable.")
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/clients/{client_id}/jobs/{job_id}/hunt/candidates/{candidate_id}/history")
def hunt_history(client_id: UUID, job_id: UUID, candidate_id: UUID, response: Response,
                 offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    raw = hunt_rpc("get_hunt_history", client_id, job_id, user, {"p_candidate_id": str(candidate_id), "p_offset": offset})
    try:
        result = HuntHistory.model_validate(raw)
    except ValidationError:
        raise HTTPException(502, "Invalid history response.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/candidates/{candidate_id}/stage")
def hunt_stage(client_id: UUID, job_id: UUID, candidate_id: UUID, data: HuntStageChange, response: Response, user=Depends(identity)):
    raw = hunt_rpc("change_hunt_stage", client_id, job_id, user, {"p_candidate_id": str(candidate_id),
                   "p_expected_stage": data.expected_stage, "p_new_stage": data.new_stage, "p_reason": data.reason})
    try:
        result = CandidateStageResult.model_validate(raw)
        if result.stage != data.new_stage:
            raise ValueError("Unexpected stage.")
    except (ValidationError, ValueError):
        raise HTTPException(502, "Stage change could not be confirmed. Reload before retrying.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/candidates/{candidate_id}/application")
def hunt_link(client_id: UUID, job_id: UUID, candidate_id: UUID, data: HuntLinkChange, response: Response, user=Depends(identity)):
    raw = hunt_rpc("link_hunt_application", client_id, job_id, user, {"p_candidate_id": str(candidate_id),
        "p_expected_application_id": str(data.expected_application_id) if data.expected_application_id else None,
        "p_expected_link_revision": data.expected_link_revision,
        "p_application_id": str(data.application_id) if data.application_id else None, "p_reason": data.reason,
        "p_confirmed_same_person": data.confirmed_same_person})
    try:
        if not isinstance(raw, dict) or set(raw) != {"linked_application_id", "link_revision", "event_id"} or type(raw["event_id"]) is not int or not 1 <= raw["event_id"] <= 9007199254740991 or type(raw["link_revision"]) is not int or raw["link_revision"] != data.expected_link_revision + 1 or raw["link_revision"] > 9007199254740991:
            raise ValueError("Invalid link result.")
        actual = UUID(raw["linked_application_id"]) if raw["linked_application_id"] is not None else None
        if actual != data.application_id:
            raise ValueError("Unexpected application.")
    except (ValueError, TypeError, KeyError):
        raise HTTPException(502, "Link could not be confirmed. Reload before retrying.") from None
    response.headers["Cache-Control"] = "no-store"
    return raw


class HuntAssessmentRequest(RecruiterAssessmentRequest):
    evidence_text: str = Field(strict=True, min_length=1, max_length=10000)
    evidence_attested: bool = Field(strict=True)
    not_search_snippet: bool = Field(strict=True)

    @field_validator("evidence_text", mode="before")
    @classmethod
    def normalize_evidence(cls, value):
        return normalize_hunt_evidence(value)

    @model_validator(mode="after")
    def require_attestation(self):
        if not self.evidence_attested or not self.not_search_snippet:
            raise ValueError("Confirm the independent, unverified evidence source.")
        return self


class HuntScoreOverride(CandidateScoreOverride):
    @field_validator("reason", mode="before")
    @classmethod
    def visible_hunt_reason(cls, value):
        if isinstance(value, str) and any(unicodedata.category(c) in ("Cc", "Cf") for c in value):
            raise ValueError("Reason must not contain invisible control characters.")
        return value


class HuntAssessmentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    candidate_id: UUID
    job_id: UUID
    version: int = Field(strict=True, ge=1, le=2147483647)
    competency_revision: int = Field(strict=True, ge=0, le=2147483647)
    competency_framework: CompetencyFramework
    evidence_text: str = Field(strict=True, min_length=1, max_length=10000)
    evidence_source: Literal["recruiter_submitted_unverified"]
    model_id: str = Field(strict=True, min_length=1, max_length=120)
    rubric_version: str = Field(strict=True, min_length=1, max_length=64)
    assessment_result: CandidateAssessmentResult
    overall_score: float | None = Field(ge=0, le=100, allow_inf_nan=False)
    coverage: float = Field(ge=0, le=100, allow_inf_nan=False)
    generated_by: UUID
    generated_at: AwareDatetime


class HuntAssessmentEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(strict=True, ge=1, le=9007199254740991)
    assessment_id: UUID
    competency_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    previous_value: StrictInt | None
    updated_value: StrictInt
    reason: ReviewReason
    actor_id: UUID
    created_at: AwareDatetime

    @model_validator(mode="after")
    def validate_scores(self):
        if (self.previous_value is not None and not 0 <= self.previous_value <= 100) or not 0 <= self.updated_value <= 100:
            raise ValueError("Invalid override score.")
        return self


class HuntAssessmentReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment: HuntAssessmentRecord | None
    overrides: list[CandidateOverrideRecord] = Field(max_length=10)
    events: list[HuntAssessmentEvent] = Field(max_length=50)
    has_more: bool = Field(strict=True)
    is_latest: bool = Field(strict=True)
    adjusted_overall_score: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    adjusted_coverage: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)


def validate_hunt_assessment_record(raw, candidate_id, job_id, owner):
    if not isinstance(raw, dict) or "id" not in raw or "assessment_id" in raw:
        raise ValueError("Invalid assessment record.")
    raw = dict(raw)
    raw["assessment_id"] = raw.pop("id")
    record = HuntAssessmentRecord.model_validate(raw)
    if (record.candidate_id != candidate_id or record.job_id != job_id or str(record.generated_by) != str(owner)
            or record.evidence_text != normalize_hunt_evidence(record.evidence_text)
            or not record.model_id.strip() or not record.rubric_version.strip()):
        raise ValueError("Invalid assessment metadata.")
    validate_hunt_assessment(record.assessment_result, record.competency_framework, record.evidence_text)
    weighted = calculate_framework_score(record.competency_framework,
               {item.competency_name: item.score for item in record.assessment_result.competencies})
    if record.overall_score != weighted["score"] or record.coverage != weighted["coverage"]:
        raise ValueError("Invalid assessment scores.")
    return record


@app.get("/clients/{client_id}/jobs/{job_id}/hunt/candidates/{candidate_id}/assessment")
def get_hunt_assessment(client_id: UUID, job_id: UUID, candidate_id: UUID, response: Response,
                        assessment_id: UUID | None = None, offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    require_isolated_recruiter_assessment_access()
    raw = hunt_rpc("get_hunt_assessment", client_id, job_id, user, {"p_candidate_id": str(candidate_id),
                   "p_offset": offset, "p_assessment_id": str(assessment_id) if assessment_id else None})
    try:
        if not isinstance(raw, dict) or set(raw) != {"assessment", "overrides", "events", "has_more", "is_latest"}:
            raise ValueError("Invalid assessment response.")
        raw = dict(raw)
        if raw["assessment"] is not None:
            raw["assessment"] = validate_hunt_assessment_record(raw["assessment"], candidate_id, job_id, user[0])
            if assessment_id and raw["assessment"].assessment_id != assessment_id:
                raise ValueError("Assessment mismatch.")
        review = HuntAssessmentReview.model_validate(raw)
        if any(str(event.actor_id) != str(user[0]) for event in review.events):
            raise ValueError("Invalid event actor.")
        if review.assessment is None:
            if review.overrides or review.is_latest:
                raise ValueError("Invalid empty review.")
        else:
            scores = {item.competency_name: item.score for item in review.assessment.assessment_result.competencies}
            if len({item.competency_name for item in review.overrides}) != len(review.overrides):
                raise ValueError("Duplicate overrides.")
            for item in review.overrides:
                if item.competency_name not in scores:
                    raise ValueError("Unknown override.")
                scores[item.competency_name] = item.score
            adjusted = calculate_framework_score(review.assessment.competency_framework, scores)
            review.adjusted_overall_score = adjusted["score"]
            review.adjusted_coverage = adjusted["coverage"]
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Saved HUNT assessment could not be verified.") from None
    response.headers["Cache-Control"] = "no-store"
    return review


class HuntVersionSummary(AssessmentVersionSummary):
    version: int = Field(strict=True, ge=1, le=2147483647)


class HuntVersionList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessments: list[HuntVersionSummary] = Field(max_length=25)
    has_more: bool = Field(strict=True)


@app.get("/clients/{client_id}/jobs/{job_id}/hunt/candidates/{candidate_id}/assessment/history")
def list_hunt_assessment_versions(client_id: UUID, job_id: UUID, candidate_id: UUID, response: Response,
                                  offset: int = Query(0, ge=0, le=1000000), user=Depends(identity)):
    require_isolated_recruiter_assessment_access()
    raw = hunt_rpc("list_hunt_assessments", client_id, job_id, user, {"p_candidate_id": str(candidate_id), "p_offset": offset})
    try:
        if not isinstance(raw, dict) or set(raw) != {"assessments", "has_more"} or not isinstance(raw["assessments"], list):
            raise ValueError("Invalid history.")
        values = []
        for item in raw["assessments"]:
            if not isinstance(item, dict) or "id" not in item or "assessment_id" in item:
                raise ValueError("Invalid history item.")
            item = dict(item)
            item["assessment_id"] = item.pop("id")
            values.append(item)
        result = HuntVersionList.model_validate({"assessments": values, "has_more": raw["has_more"]})
        if any(str(item.generated_by) != str(user[0]) for item in result.assessments):
            raise ValueError("Invalid history owner.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Invalid assessment history response.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/candidates/{candidate_id}/score-override")
def override_hunt_score(client_id: UUID, job_id: UUID, candidate_id: UUID, data: HuntScoreOverride,
                        response: Response, user=Depends(identity)):
    require_isolated_recruiter_assessment_access()
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in data.reason):
        raise HTTPException(422, "Invalid override reason.")
    raw = hunt_rpc("override_hunt_competency_score", client_id, job_id, user, {
        "p_candidate_id": str(candidate_id), "p_expected_assessment_id": str(data.assessment_id),
        "p_competency_name": data.competency_name, "p_expected_score": data.expected_score,
        "p_expected_event_id": data.expected_event_id, "p_new_score": data.new_score, "p_reason": data.reason})
    try:
        result = CandidateOverrideResult.model_validate(raw)
        if result.assessment_id != data.assessment_id or result.competency_name != data.competency_name or result.score != data.new_score:
            raise ValueError("Invalid override.")
    except (ValidationError, ValueError):
        raise HTTPException(502, "Override could not be confirmed. Reload before retrying.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@app.post("/clients/{client_id}/jobs/{job_id}/hunt/candidates/{candidate_id}/assessment", status_code=201)
def create_hunt_assessment(client_id: UUID, job_id: UUID, candidate_id: UUID, data: HuntAssessmentRequest,
                           response: Response, user=Depends(identity)):
    require_candidate_generation_privacy()
    model = require_recruiter_assessment_mode()
    token = require_hunt_job(client_id, job_id, user)
    owner = user[0]
    session_id = verified_assessment_session_id(owner, token)
    require_assessment_service_ready()
    retry = _assessment_dispatch_limiter.acquire()
    if retry:
        raise HTTPException(429, "Assessment capacity is temporarily unavailable.", headers={"Retry-After": str(retry)})
    created = False
    dispatched = False
    try:
        reservation = cloud("POST", "/rest/v1/rpc/reserve_hunt_assessment", token, json={
            "p_client_id": str(client_id), "p_job_id": str(job_id), "p_candidate_id": str(candidate_id),
            "p_request_id": str(data.request_id), "p_evidence_text": data.evidence_text,
            "p_evidence_attested": data.evidence_attested, "p_not_search_snippet": data.not_search_snippet})
        if not isinstance(reservation, dict):
            raise HTTPException(503, "Assessment could not be confirmed. Reload before retrying.")
        state = reservation.get("state")
        if state == "pending" and set(reservation) == {"state"}:
            raise HTTPException(409, "Assessment request is still pending. Reload or contact the local operator.")
        if state == "failed" and set(reservation) == {"state"}:
            raise HTTPException(409, "Assessment request failed before dispatch. Reload before starting a new attempt.")
        if state == "complete" and set(reservation) == {"state", "assessment"}:
            try:
                previous = validate_hunt_assessment_record(reservation["assessment"], candidate_id, job_id, owner)
            except (ValidationError, ValueError, TypeError):
                raise HTTPException(502, "Saved assessment could not be verified.") from None
            if previous.assessment_id != data.request_id or previous.evidence_text != data.evidence_text:
                raise HTTPException(502, "Assessment could not be confirmed.")
            review = get_hunt_assessment(client_id, job_id, candidate_id, response, data.request_id, 0, user)
            if review.assessment != previous:
                raise HTTPException(502, "Assessment could not be confirmed.")
            return {"assessment": review.assessment}
        expected = {"state", "request_id", "competency_revision", "competency_framework", "evidence_text", "evidence_source"}
        if state != "created" or set(reservation) != expected or reservation["request_id"] != str(data.request_id) or reservation["evidence_text"] != data.evidence_text or reservation["evidence_source"] != EVIDENCE_SOURCE or type(reservation["competency_revision"]) is not int or not 0 <= reservation["competency_revision"] <= 2147483647:
            raise HTTPException(503, "Assessment could not be confirmed. Reload before retrying.")
        created = True
        try:
            framework = CompetencyFramework.model_validate(reservation["competency_framework"])
            dispatched = True
            generated = generate_hunt_assessment(framework, data.evidence_text)
            if not isinstance(generated, CandidateAssessmentResult):
                raise ValueError("Invalid assessment.")
            validate_hunt_assessment(generated, framework, data.evidence_text)
        except (CandidateAssessmentGenerationError, ValidationError, ValueError):
            raise HTTPException(502, "Candidate assessment could not be generated.") from None
        profile = cloud("GET", "/auth/v1/user", token)
        if not isinstance(profile, dict) or profile.get("id") != str(owner) or verified_assessment_session_id(owner, token) != session_id:
            raise HTTPException(401, "Recruiter session expired or invalid.")
        saved = assessment_service_rpc("finalize_hunt_assessment", {"p_request_id": str(data.request_id),
            "p_recruiter_id": str(owner), "p_session_id": str(session_id), "p_model_id": model,
            "p_rubric_version": "v1", "p_assessment_result": generated.model_dump(mode="json")})
        try:
            record = validate_hunt_assessment_record(saved, candidate_id, job_id, owner)
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(502, "Saved assessment could not be verified.") from None
        if (record.assessment_id != data.request_id or record.competency_revision != reservation["competency_revision"]
                or record.competency_framework != framework or record.evidence_text != data.evidence_text
                or record.assessment_result != generated or record.model_id != model or record.rubric_version != "v1"):
            raise HTTPException(502, "Saved assessment could not be verified.")
        response.headers["Cache-Control"] = "no-store"
        return {"assessment": record}
    except Exception:
        if created and not dispatched:
            fail_assessment_request("fail_hunt_assessment", data.request_id, owner, session_id)
        raise
    finally:
        _assessment_dispatch_limiter.release()

# Hiring-manager workspace: deliberately unavailable outside a verified,
# explicitly enabled isolated local runtime. Authentication remains Supabase
# Auth; invitation possession alone never authorizes access.
def require_manager_workspace():
    require_isolated_recruiter_assessment_access()
    if os.getenv("MANAGER_WORKSPACE_DEV_ENABLED") != "true":
        raise HTTPException(503, "Manager workspace is unavailable.")


def manager_owner_rpc(name, client_id, job_id, user, extra=None):
    require_manager_workspace()
    if name in ("manager_list_access", "manager_revoke_access"):
        # Metadata-only discovery/revocation must remain available after a job
        # is deactivated; ownership and the active Auth session still apply.
        require_application_link_mode()
        client_access(client_id, user)
        result = rows("talent_roles", user, {"id": str(job_id), "client_id": str(client_id)}, "id,client_id,owner_id")
        if (not isinstance(result, list) or len(result) != 1 or not isinstance(result[0], dict)
                or result[0].get("id") != str(job_id) or result[0].get("client_id") != str(client_id)
                or result[0].get("owner_id") != str(user[0])):
            raise HTTPException(404, "Requisition unavailable.")
        token = user[1]
    else:
        _, token = require_owned_application_job(client_id, job_id, user)
    return cloud("POST", "/rest/v1/rpc/" + name, token, json={
        "p_client_id": str(client_id), "p_job_id": str(job_id), **(extra or {})})


def manager_rpc(name, user, extra=None):
    require_manager_workspace()
    return cloud("POST", "/rest/v1/rpc/" + name, user[1], json=extra or {})


def require_manager_offboarding():
    require_manager_workspace()
    if os.getenv("MODULE9_MANAGER_OFFBOARDING_DEV_ENABLED") != "true":
        raise HTTPException(503, "Manager offboarding is unavailable.")


@app.get("/clients/{client_id}/jobs/{job_id}/manager-offboarding")
def list_manager_offboarding(client_id: UUID, job_id: UUID, response: Response,
                             version: int = Query(ge=1, le=2147483647),
                             offset: int = Query(default=0, ge=0, le=1000000), user=Depends(identity)):
    require_manager_offboarding()
    raw = manager_rpc("m9_manager_offboarding_list", user, {"p_client_id": str(client_id), "p_job_id": str(job_id),
                                                             "p_version": version, "p_offset": offset})
    try:
        if not isinstance(raw, dict) or set(raw) != {"items", "has_more"} or type(raw["has_more"]) is not bool or not isinstance(raw["items"], list) or len(raw["items"]) > 50:
            raise ValueError("Invalid offboarding response.")
        items = [ManagerOffboardingRecord.model_validate(item) for item in raw["items"]]
        if len({item.id for item in items}) != len(items):
            raise ValueError("Duplicate invitation.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Manager offboarding could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"items": items, "has_more": raw["has_more"]}


@app.post("/clients/{client_id}/jobs/{job_id}/manager-offboarding/{invitation_id}/revoke")
def revoke_manager_offboarding(client_id: UUID, job_id: UUID, invitation_id: UUID, data: ManagerRevokeInput,
                               response: Response, user=Depends(identity)):
    require_manager_offboarding()
    if not invitation_id.int:
        raise HTTPException(422, "Invalid invitation.")
    raw = manager_rpc("m9_manager_offboarding_revoke", user, {"p_client_id": str(client_id), "p_job_id": str(job_id),
        "p_invite_id": str(invitation_id), "p_expected_revision": data.expected_revision, "p_request_id": str(data.request_id)})
    try:
        item = ManagerOffboardingRecord.model_validate(raw)
        if item.id != invitation_id or item.state != "revoked" or item.revision != data.expected_revision + 1:
            raise ValueError("Revocation mismatch.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Manager offboarding could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return item


def manager_service_rpc(name, user, extra=None):
    require_manager_workspace()
    actor, token = user
    session = verified_assessment_session_id(actor, token)
    return assessment_service_rpc(name, {
        "p_actor_id": str(actor), "p_session_id": str(session), **(extra or {})})


def _manager_access(raw, *, owner=None, manager=None, client=None, job=None, version=None, invitation=None):
    try:
        item = ManagerAccess.model_validate(raw)
        if ((owner is not None and item.owner_id != UUID(str(owner))) or
                (manager is not None and item.manager_id != UUID(str(manager))) or
                (client is not None and item.client_id != client) or
                (job is not None and item.job_id != job) or
                (version is not None and item.version != version) or
                (invitation is not None and item.id != invitation)):
            raise ValueError("Invalid manager scope.")
        return item
    except (ValidationError, ValueError, TypeError, AttributeError):
        raise HTTPException(502, "Manager access could not be confirmed.") from None


def _manager_items(raw, model, *, limit=250):
    try:
        if not isinstance(raw, dict) or set(raw) != {"items"} or not isinstance(raw["items"], list) or len(raw["items"]) > limit:
            raise ValueError("Invalid manager response.")
        return [model.model_validate(item) for item in raw["items"]]
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Manager access could not be confirmed.") from None


def _manager_invitation_parts(code):
    # Exactly the canonical UUID and the 32-byte URL-safe random secret issued
    # by this service. Never include the code in a URL, database or log.
    import re
    if not isinstance(code, str) or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.[A-Za-z0-9_-]{43}", code, flags=re.IGNORECASE | re.ASCII):
        raise HTTPException(422, "Invalid invitation.")
    invitation, secret = code.split(".", 1)
    invitation_id = UUID(invitation)
    if not invitation_id.int:
        raise HTTPException(422, "Invalid invitation.")
    return invitation_id, hashlib.sha256(secret.encode("ascii")).hexdigest()


@app.post("/clients/{client_id}/jobs/{job_id}/manager-invitations")
def create_manager_invitation(client_id: UUID, job_id: UUID, data: ManagerInviteInput,
                              response: Response, user=Depends(identity)):
    require_manager_workspace()
    require_owned_application_job(client_id, job_id, user)
    if not data.invite_id.int or not data.manager_id.int or data.manager_id == UUID(str(user[0])):
        raise HTTPException(422, "Invalid invitation.")
    # Enforce the same runtime and source gates as an owner snapshot read
    # before creating any invitation, including HUNT and captured domains.
    read_shortlist_release(client_id, job_id, data.version, user)
    secret = secrets.token_urlsafe(32)
    digest = hashlib.sha256(secret.encode("ascii")).hexdigest()
    raw = manager_service_rpc("manager_create_invite", user, {
        "p_client_id": str(client_id), "p_job_id": str(job_id), "p_version": data.version,
        "p_invite_id": str(data.invite_id), "p_manager_id": str(data.manager_id), "p_digest": digest})
    access = _manager_access(raw, owner=user[0], manager=data.manager_id, client=client_id,
                             job=job_id, version=data.version, invitation=data.invite_id)
    if access.state != "pending" or access.revision != 1:
        raise HTTPException(502, "Manager invitation could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"invitation": access, "code": f"{data.invite_id}.{secret}"}


@app.get("/clients/{client_id}/jobs/{job_id}/manager-invitations")
def list_manager_invitations(client_id: UUID, job_id: UUID, response: Response,
                             version: int = Query(ge=1, le=2147483647), user=Depends(identity)):
    raw = manager_owner_rpc("manager_list_access", client_id, job_id, user, {"p_version": version})
    items = _manager_items(raw, ManagerAccess, limit=100)
    for item in items:
        _manager_access(item, owner=user[0], client=client_id, job=job_id, version=version)
    if len({item.id for item in items}) != len(items):
        raise HTTPException(502, "Manager access could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"items": items}


@app.post("/clients/{client_id}/jobs/{job_id}/manager-invitations/{invitation_id}/revoke")
def revoke_manager_invitation(client_id: UUID, job_id: UUID, invitation_id: UUID,
                              data: ManagerRevokeInput, response: Response, user=Depends(identity)):
    raw = manager_owner_rpc("manager_revoke_access", client_id, job_id, user, {
        "p_invite_id": str(invitation_id), "p_expected_revision": data.expected_revision,
        "p_request_id": str(data.request_id)})
    access = _manager_access(raw, owner=user[0], client=client_id, job=job_id, invitation=invitation_id)
    if access.state != "revoked" or access.revision != data.expected_revision + 1:
        raise HTTPException(502, "Manager revocation could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return access


@app.post("/manager/invitations/redeem")
def redeem_manager_invitation(data: ManagerRedeemInput, response: Response, user=Depends(identity)):
    require_manager_workspace()
    invitation, digest = _manager_invitation_parts(data.code)
    raw = manager_service_rpc("manager_redeem_invite", user, {
        "p_invite_id": str(invitation), "p_digest": digest})
    access = _manager_access(raw, manager=user[0], invitation=invitation)
    if access.state != "active":
        raise HTTPException(502, "Manager invitation could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return access


@app.get("/manager/grants")
def list_manager_grants(response: Response, user=Depends(identity)):
    items = _manager_items(manager_rpc("manager_list_grants", user), ManagerAccess, limit=100)
    if any(item.manager_id != UUID(str(user[0])) or item.state != "active" for item in items) or len({item.id for item in items}) != len(items):
        raise HTTPException(502, "Manager access could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"items": items}


def _manager_release(invitation_id, user):
    raw = manager_rpc("manager_get_release", user, {"p_invite_id": str(invitation_id)})
    if not isinstance(raw, dict) or set(raw) != {"access", "release"}:
        raise HTTPException(502, "Manager release could not be confirmed.")
    access = _manager_access(raw["access"], manager=user[0], invitation=invitation_id)
    if access.state != "active":
        raise HTTPException(502, "Manager release could not be confirmed.")
    release = validate_shortlist_release(raw["release"], access.client_id, access.job_id, access.owner_id, access.version)
    return access, release


@app.get("/manager/grants/{invitation_id}")
def get_manager_release(invitation_id: UUID, response: Response, user=Depends(identity)):
    access, release = _manager_release(invitation_id, user)
    response.headers["Cache-Control"] = "no-store"
    return {"access": access, "release": release}


@app.get("/manager/grants/{invitation_id}/export")
def export_manager_release(invitation_id: UUID, format: Literal["pdf", "xlsx"], user=Depends(identity)):
    # Render only the snapshot returned by the signed manager RPC. Never use
    # the owner endpoint or an independently supplied client, job or version.
    if not _shortlist_export_capacity.acquire(blocking=False):
        raise HTTPException(429, "Shortlist export capacity is busy. Try again later.", headers={"Cache-Control": "no-store"})
    try:
        access, release = _manager_release(invitation_id, user)
        try:
            data = export_pdf(release) if format == "pdf" else export_xlsx(release)
        except ExportError as exc:
            raise HTTPException(exc.status, str(exc)) from None
    finally:
        _shortlist_export_capacity.release()
    mime = "application/pdf" if format == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content=data, media_type=mime, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                    "Content-Disposition": f'attachment; filename="shortlist-v{access.version}.{format}"'})


@app.get("/manager/grants/{invitation_id}/feedback")
def list_manager_feedback(invitation_id: UUID, response: Response, user=Depends(identity)):
    _, release = _manager_release(invitation_id, user)
    items = _manager_items(manager_rpc("manager_list_feedback", user, {"p_invite_id": str(invitation_id)}), ManagerFeedback)
    candidates = {(item.kind, item.id) for item in release.items}
    if any(item.invitation_id != invitation_id or item.actor_id != UUID(str(user[0])) or
           (item.candidate_kind, item.candidate_id) not in candidates for item in items):
        raise HTTPException(502, "Manager feedback could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"items": items}


@app.post("/manager/grants/{invitation_id}/feedback")
def write_manager_feedback(invitation_id: UUID, data: ManagerFeedbackInput, response: Response, user=Depends(identity)):
    # Recheck the exact snapshot and all runtime gates before a write. The
    # database independently checks the grant and membership under its locks.
    _, release = _manager_release(invitation_id, user)
    if not any(item.kind == data.candidate_kind and item.id == data.candidate_id for item in release.items):
        raise HTTPException(404, "Candidate unavailable.")
    raw = manager_rpc("manager_write_feedback", user, {
        "p_invite_id": str(invitation_id), "p_kind": data.candidate_kind,
        "p_candidate_id": str(data.candidate_id), "p_expected_revision": data.expected_revision,
        "p_request_id": str(data.request_id), "p_strengths": data.strengths,
        "p_concerns": data.concerns, "p_questions": data.questions})
    try:
        item = ManagerFeedback.model_validate(raw)
        if (item.invitation_id != invitation_id or item.actor_id != UUID(str(user[0])) or
                item.candidate_kind != data.candidate_kind or item.candidate_id != data.candidate_id or
                item.request_id != data.request_id or item.revision != data.expected_revision + 1 or
                (item.strengths, item.concerns, item.questions) != (data.strengths, data.concerns, data.questions)):
            raise ValueError("Feedback differs from the submitted request.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Manager feedback could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return item


@app.get("/clients/{client_id}/jobs/{job_id}/manager-feedback")
def owner_manager_feedback(client_id: UUID, job_id: UUID, response: Response,
                           version: int = Query(ge=1, le=2147483647), user=Depends(identity)):
    access_rows = _manager_items(manager_owner_rpc("manager_list_access", client_id, job_id, user, {"p_version": version}), ManagerAccess, limit=100)
    access = {row.id: _manager_access(row, owner=user[0], client=client_id, job=job_id, version=version) for row in access_rows}
    if len(access) != len(access_rows):
        raise HTTPException(502, "Manager access could not be confirmed.")
    release = read_shortlist_release(client_id, job_id, version, user)
    candidates = {(item.kind, item.id) for item in release.items}
    raw = manager_owner_rpc("manager_owner_feedback", client_id, job_id, user, {"p_version": version})
    items = _manager_items(raw, ManagerFeedback)
    if any(item.invitation_id not in access or item.actor_id != access[item.invitation_id].manager_id or
           (item.candidate_kind, item.candidate_id) not in candidates for item in items):
        raise HTTPException(502, "Manager feedback could not be confirmed.")
    response.headers["Cache-Control"] = "no-store"
    return {"items": items}


@app.get("/clients/{client_id}/jobs/{job_id}/manager-history")
def owner_manager_history(client_id: UUID, job_id: UUID, response: Response,
                          version: int = Query(ge=1, le=2147483647), user=Depends(identity)):
    access_rows = _manager_items(manager_owner_rpc("manager_list_access", client_id, job_id, user, {"p_version": version}), ManagerAccess, limit=100)
    access = {row.id: _manager_access(row, owner=user[0], client=client_id, job=job_id, version=version) for row in access_rows}
    if len(access) != len(access_rows):
        raise HTTPException(502, "Manager access could not be confirmed.")
    release = read_shortlist_release(client_id, job_id, version, user)
    candidates = {(item.kind, item.id) for item in release.items}
    raw = manager_owner_rpc("manager_owner_history", client_id, job_id, user, {"p_version": version})
    try:
        if not isinstance(raw, dict) or set(raw) != {"events"} or not isinstance(raw["events"], list) or len(raw["events"]) > 250:
            raise ValueError("Invalid history.")
        events = [ManagerAuditEvent.model_validate(event) for event in raw["events"]]
        if (len({event.id for event in events}) != len(events) or any(
                event.invitation_id not in access or
                event.actor_id != (UUID(str(user[0])) if event.action in ("invited", "revoked")
                                   else access[event.invitation_id].manager_id) or
                (event.action == "feedback" and (event.candidate_kind, event.candidate_id) not in candidates)
                for event in events)):
            raise ValueError("Invalid manager history scope.")
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(502, "Manager history could not be confirmed.") from None
    response.headers["Cache-Control"] = "no-store"
    return {"events": events}


# Module 9 development foundation: the router and its independent database
# gate do not change authorization for any existing application endpoints.
from module9_access import make_access_router
from module9_stage_settings import make_stage_settings_router
from module9_interviewer import make_interviewer_router
from module9_score_preview import make_score_preview_router

app.include_router(make_access_router(
    identity,
    require_isolated_recruiter_assessment_access,
    lambda name, user, payload: cloud("POST", "/rest/v1/rpc/" + name, user[1], json=payload),
))
app.include_router(make_stage_settings_router(
    identity,
    require_isolated_recruiter_assessment_access,
    lambda name, user, payload: cloud("POST", "/rest/v1/rpc/" + name, user[1], json=payload),
))
app.include_router(make_interviewer_router(
    identity,
    require_isolated_recruiter_assessment_access,
    lambda name, user, payload: cloud("POST", "/rest/v1/rpc/" + name, user[1], json=payload),
))

app.include_router(make_score_preview_router(
    identity,
    require_isolated_recruiter_assessment_access,
    lambda name, user, payload: cloud("POST", "/rest/v1/rpc/" + name, user[1], json=payload),
))
