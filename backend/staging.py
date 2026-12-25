"""Private tester entry point for the Railway staging service."""
import hmac
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs
from main import apply_security_headers
import jwt
from main import SafeAccessLogMiddleware
from fastapi import Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from invitations import routes
from main import ORIGIN, SWAGGER_CSP, app, auth_action_retry_after

PASSCODE = os.environ["TESTER_PASSCODE"]
EXPIRES = int(os.environ["TESTER_EXPIRES_AT"])
SIGNING_SECRET = os.environ["TESTER_SIGNING_SECRET"]
if min(len(PASSCODE), len(SIGNING_SECRET)) < 32 or not ORIGIN.startswith("https://"):
    raise RuntimeError("Staging requires a random tester passcode and an HTTPS origin.")

SESSION_KEY = hmac.digest(SIGNING_SECRET.encode(), PASSCODE.encode(), "sha256")
COOKIE = "__Host-recruiter-test"
INVITE_UI = Path(__file__).with_name("tester_ui")
INVITE_POSTS = {"/invitation/accept", "/invitation/password", "/invitation/login", "/invitation/logout", "/password-recovery/request", "/password-recovery/reset", "/auth/verify-link", "/auth/invite-password", "/recruiter-access-requests"}
WEB = Path(__file__).with_name("web")
CONTENT_SECURITY_POLICY = (
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)
PUBLIC_PAGES = {"/": "index.html", "/login": "login.html", "/signup": "signup.html", "/invitation": "invitation.html", "/forgot-password": "forgot-password.html", "/reset-password": "reset-password.html", "/auth/callback": "auth/callback.html"}
PASSCODE_DESTINATIONS = {"login": "/login?access=passcode", "signup": "/signup?access=passcode"}


def gate_page(destination="login", error=""):
    styles = "".join(
        f'<link rel="stylesheet" href="/{asset.relative_to(WEB).as_posix()}">'
        for asset in sorted((WEB / "_next/static/css").glob("*.css"))
    )
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Tester access</title>{styles}</head>
<body><main class="panel auth-panel passcode-panel"><h1>Tester access</h1>
<p>Enter the staging passcode to open the recruiter workspace.</p>
<form action="/tester-access" method="post"><label>Staging passcode<input type="password"
name="passcode" required autocomplete="off"></label>
<input type="hidden" name="destination" value="{destination}">
<button class="btn">Open test app</button></form>
<p><a href="/invitation?login=1">Invited recruiter? Log in</a></p>
<p role="status">{error}</p></main></body></html>""", status_code=401)


def valid_session(token):
    try:
        jwt.decode(token, SESSION_KEY, algorithms=["HS256"], audience="recruiter-staging",
                   options={"require": ["exp", "aud"]})
        return True
    except jwt.InvalidTokenError:
        return False


@app.middleware("http")
async def tester_gate(request: Request, call_next):
    path = request.url.path
    if path == "/health" and request.method == "GET":
        return await call_next(request)
    if time.time() >= EXPIRES:
        response = HTMLResponse("This tester pass has expired.", status_code=403)
    elif request.method in {"GET", "HEAD"} and path in PUBLIC_PAGES:
        response = FileResponse(WEB / PUBLIC_PAGES[path])
    elif request.method in {"GET", "HEAD"} and path.startswith("/_next/static/"):
        response = await call_next(request)
    elif path == "/tester-access" and request.method == "GET":
        destination = request.query_params.get("destination", "login")
        response = gate_page(destination if destination in PASSCODE_DESTINATIONS else "login")
    elif path == "/invitation/app.js" and request.method == "GET":
        response = FileResponse(INVITE_UI / "review.js", media_type="application/javascript")
    elif path == "/auth/send-email" and request.method == "POST":
        # Public to the Auth service only; the handler verifies its signed raw body.
        response = await call_next(request)
    elif path in INVITE_POSTS and request.method == "POST":
        if request.headers.get("origin") != ORIGIN:
            response = JSONResponse({"detail": "Use the staging invitation page."}, status_code=403)
        else:
            response = await call_next(request)
    elif path == "/tester-access" and request.method == "POST":
        response = await unlock(request)
    elif valid_session(request.cookies.get(COOKIE, "")):
        response = await call_next(request)
    elif request.method == "GET" and path == "/workspace":
        response = RedirectResponse("/login?expired=1", status_code=303)
    else:
        response = JSONResponse({"detail": "Tester access required."}, status_code=401)
    apply_security_headers(response.headers)
    content_type = response.headers.get(
        "content-type", ""
    ).split(";", 1)[0].strip().lower()

    if content_type == "text/html":
        # Trust only the exact, stricter docs policy set by the local docs
        # handler. Raw URL paths can include an ASGI root_path prefix.
        if response.headers.get("Content-Security-Policy") != SWAGGER_CSP:
            response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"

    return response


async def unlock(request):
    origin = request.headers.get("origin")
    fetch_site = request.headers.get("sec-fetch-site")
    same_site_form = origin == ORIGIN or (origin in (None, "null") and fetch_site == "same-origin")
    if not same_site_form:
        return HTMLResponse("Open the test link and try again.", status_code=403)
    if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
        return HTMLResponse("Use the tester access form.", status_code=415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 2048:
            return HTMLResponse("Form too large.", status_code=413)
        data.extend(chunk)
    form = parse_qs(data.decode("utf-8", errors="replace"))
    destination = form.get("destination", ["login"])[0]
    # Existing passcode forms may contain one of the original page paths.
    destination = destination.strip("/")
    if destination not in PASSCODE_DESTINATIONS:
        destination = "login"
    retry = auth_action_retry_after(request, "tester_access")
    if retry:
        return HTMLResponse(
            "Too many attempts. Try again later.", status_code=429,
            headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
        )
    supplied = form.get("passcode", [""])[0]
    if not secrets.compare_digest(supplied.encode(), PASSCODE.encode()):
        return gate_page(destination, "Incorrect passcode. Try again.")
    response = RedirectResponse(PASSCODE_DESTINATIONS[destination], status_code=303)
    set_gate_cookie(response)
    return response


def set_gate_cookie(response):
    now = int(time.time())
    until = min(EXPIRES, now + 8 * 3600)
    token = jwt.encode({"aud": "recruiter-staging", "exp": until}, SESSION_KEY, algorithm="HS256")
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="lax",
                        path="/", max_age=until-now)
    return response


app.include_router(routes(set_gate_cookie))


@app.post("/invitation/logout", include_in_schema=False)
async def logout():
    response = JSONResponse({"signed_out": True})
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


@app.get("/workspace", include_in_schema=False)
async def workspace():
    return FileResponse(WEB / "workspace.html")


@app.get("/apply", include_in_schema=False)
async def apply_page():
    return FileResponse(WEB / "apply.html")


app.mount("/", StaticFiles(directory=WEB, html=True), name="tester-frontend")
app.add_middleware(SafeAccessLogMiddleware)
