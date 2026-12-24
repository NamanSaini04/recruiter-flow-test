"""Shared, deliberately restrictive boundary for isolated assessment work."""
import os
from urllib.parse import urlsplit


def is_isolated_assessment_runtime(base, origin):
    if (os.getenv("RECRUITER_ASSESSMENT_DEV_ENABLED") != "true"
            or os.getenv("ASSESSMENT_ISOLATED_LOCAL_ONLY") != "true"
            or any(value for key, value in os.environ.items() if key.startswith(("RAILWAY_", "VERCEL_", "RENDER_"))
                   or key in ("RENDER", "VERCEL", "K_SERVICE", "DYNO", "AWS_LAMBDA_FUNCTION_NAME",
                              "FLY_APP_NAME", "GAE_ENV", "FUNCTION_TARGET", "AZURE_FUNCTIONS_ENVIRONMENT"))
            or any(os.getenv(key) for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"))):
        return False
    try:
        backend = urlsplit(base)
        frontend = urlsplit(origin)
        return (backend.scheme == "http" and backend.hostname == "127.0.0.1" and backend.port is not None and backend.port > 0
                and str(backend.port) == os.getenv("ASSESSMENT_LOCAL_SUPABASE_PORT")
                and frontend.scheme == "http" and frontend.hostname in ("localhost", "127.0.0.1") and frontend.port is not None and frontend.port > 0
                and all(not (url.username or url.password or url.query or url.fragment or url.path not in ("", "/"))
                        for url in (backend, frontend)))
    except ValueError:
        return False
