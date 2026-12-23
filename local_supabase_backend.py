import os
import sys
import json
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

root = Path(__file__).resolve().parent

test_project = Path.home() / "supabase-m1-test.QKQvfL"

if os.getenv("RAILWAY_ENVIRONMENT"):
    raise SystemExit("This script is for local testing only.")

result = subprocess.run(
    ["npx", "supabase@3.7.0", "status", "-o", "json"],
    cwd=test_project,
    capture_output=True,
    text=True,
    check=True,
)

config = json.loads(result.stdout)

base = config["API_URL"].rstrip("/")
parsed = urlsplit(base)

if (
    parsed.scheme != "http"
    or parsed.hostname not in ("127.0.0.1", "localhost")
    or not parsed.port
    or parsed.username
    or parsed.password
    or parsed.path
    or parsed.query
    or parsed.fragment
):
    raise SystemExit("Refusing to connect to a non-local API.")

base = f"http://127.0.0.1:{parsed.port}"

key = (
    config.get("ANON_KEY")
    or config.get("PUBLISHABLE_KEY")
)

if not key:
    raise SystemExit("Local Supabase public key unavailable.")

os.environ["APP_MODE"] = "cloud"
os.environ["FRONTEND_ORIGIN"] = "http://localhost:3000"
os.environ["SUPABASE_URL"] = base.replace("http://", "https://", 1)
os.environ["SUPABASE_PUBLISHABLE_KEY"] = key

os.environ["JD_AI_ENABLED"] = "false"
os.environ["COMPETENCY_AI_ENABLED"] = "false"

allow_assessment_ai = (
    os.getenv("CANDIDATE_ASSESSMENT_AI_ENABLED") == "true"
    and bool(
        os.getenv(
            "CANDIDATE_ASSESSMENT_DEMO_APPLICATION_ID",
            "",
        ).strip()
    )
)

if (
    os.getenv("LOCAL_ALLOW_SCREENING_AI") != "true"
    and not allow_assessment_ai
):
    os.environ.pop("OPENAI_API_KEY", None)

sys.path.insert(0, str(root / "backend"))

import main

if main.LOCAL:
    raise SystemExit("Unexpected SQLite mode.")

# Use local HTTP only within this isolated test process.
main.BASE = base
os.environ["SUPABASE_URL"] = base

print("Integration mode: Supabase")
print("Supabase API:", main.BASE)
print("Backend port: 8001")

uvicorn.run(
    main.app,
    host="127.0.0.1",
    port=8001,
    access_log=False,
)