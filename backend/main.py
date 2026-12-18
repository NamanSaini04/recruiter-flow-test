"""Client and requisition API. Cloud mode uses Supabase Auth and its RLS-protected Data API."""
import os
import secrets
import sqlite3
import time
import json
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import jwt
from fastapi import File, UploadFile
from jd_parser import JDParseError, MAX_FILE_SIZE, extract_jd
from jd_requirements import JDRequirements, JDExtractionInput
from jd_extractor import JDExtractionError, extract_requirements
from competency_framework import CompetencyFramework

from competency_generator import (
    CompetencyGenerationInput,
    CompetencyGenerationError,
    generate_competencies,
)
from datetime import date
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import model_validator
from pydantic import ValidationError
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    EmailStr,
    field_validator,
)
from typing import Annotated, Literal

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
    if not BASE.startswith("https://"):
        raise RuntimeError("SUPABASE_URL must use HTTPS.")

app = FastAPI(title="AI by AI | Requisitions")
app.add_middleware(CORSMiddleware, allow_origins=[ORIGIN], allow_headers=["Authorization","Content-Type"],
                   allow_methods=["GET","POST","PATCH"])
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
bearer = HTTPBearer(auto_error=False)
DEMO_ID = "4a96ad91-eeaf-4bbb-b438-aae2e6fdbb56"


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
    if response.status_code in (400,401,403) and path.startswith("/auth/"):
        raise HTTPException(401, "Sign in again or check your credentials.")
    if response.status_code == 409:
        raise HTTPException(409, "The record conflicts with an existing entry.")
    if response.status_code in (401,403,429):
        raise HTTPException(response.status_code, "Request declined by the service.")
    raise HTTPException(502, "Upstream request failed. Check service configuration.")


@app.get("/health")
def health():
    return {"status":"ok"}


@app.post("/session")
def sign_in(data: Login):
    if LOCAL:
        if data.email != "demo@example.test" or not secrets.compare_digest(data.password.encode(), PASSWORD.encode()):
            raise HTTPException(401, "Check the demo credentials.")
        token = jwt.encode({"sub":DEMO_ID, "aud":"local-demo", "exp":int(time.time())+3600}, SECRET, algorithm="HS256")
    else:
        token = cloud("POST", "/auth/v1/token?grant_type=password", json=data.model_dump())["access_token"]
    return {"access_token":token}


def identity(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if not credentials:
        raise HTTPException(401, "Sign in first.")
    token = credentials.credentials
    if LOCAL:
        try:
            owner = jwt.decode(token, SECRET, algorithms=["HS256"], audience="local-demo", options={"require":["exp","sub"]})["sub"]
        except jwt.InvalidTokenError:
            raise HTTPException(401, "Session expired or invalid.")
    else:
        owner = cloud("GET", "/auth/v1/user", token)["id"]
    return owner, token

def encode_sqlite_record(record):
    result = dict(record)

    for field in (
        "jd_requirements",
        "competency_framework",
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
    match = {"owner_id": owner, **filters}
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
        "id": str(uuid4()),
        "owner_id": owner,
        **fields,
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

    return record



def client_access(client_id, user):
    if not rows("talent_clients", user, {"id":str(client_id)}, "id"):
        raise HTTPException(404, "Client unavailable.")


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
        "id,client_id,title,location,status,"
        "job_description,jd_requirements,competency_framework,hiring_manager_notes,"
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
    assignments = ", ".join(
        f"{key}=?" for key in changes
    )

    where = " AND ".join(
        f"{key}=?" for key in match
    )

    with closing(connect()) as db:
        try:
            with db:
                updated = db.execute(
                    f"UPDATE talent_roles SET {assignments} "
                    f"WHERE {where} RETURNING *",
                    [*stored_changes.values(), *match.values()],
                ).fetchall()

        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                409, "The update conflicts with an existing record."
            ) from exc

    if not updated:
        raise HTTPException(404, "Draft requisition unavailable.")

    return decode_sqlite_record(updated[0])

@app.post("/clients/{client_id}/jd-text")
def upload_jd(
    client_id: UUID,
    file: UploadFile = File(...),
    user=Depends(identity),
):
    try:
        client_access(client_id, user)
        data = file.file.read(MAX_FILE_SIZE + 1)
        text = extract_jd(file.filename or "", data)
        return {"text": text}
    except JDParseError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    finally:
        file.file.close()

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

    try:
        return generate_competencies(data)

    except CompetencyGenerationError as exc:
        raise HTTPException(
            503,
            "Unable to generate competencies. Please try again.",
        ) from exc

class Signup(Login):
    email: str = Field(max_length=320, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=1024)


@app.post("/signup", status_code=202)
def sign_up(data: Signup):
    if LOCAL:
        raise HTTPException(503, "Signup requires Supabase mode.")

    try:
        result = httpx.post(
            f"{BASE}/auth/v1/signup",
            headers={"apikey": KEY},
            params={"redirect_to": f"{ORIGIN}/login"},
            json=data.model_dump(),
            timeout=10,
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