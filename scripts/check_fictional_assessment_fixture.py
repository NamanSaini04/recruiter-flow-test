#!/usr/bin/env python3
"""Offline preflight for an operator-supplied, fictional worker claim.

This does not connect to Supabase, read Storage, register a fixture or prove
authorization. Never use real candidate data or put credentials in the file.
"""
import json
import re
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from bulk_assessment_worker import build_fixture_result, validate_fixture_binding  # noqa: E402

MAX_INPUT = 1024 * 1024


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate field")
        result[key] = value
    return result


def reject_constant(_):
    raise ValueError("Invalid JSON number")


def preflight(path):
    with open(path, "rb") as source:
        content = source.read(MAX_INPUT + 1)
    if len(content) > MAX_INPUT:
        raise ValueError("Input too large")
    data = json.loads(content, object_pairs_hook=unique_object, parse_constant=reject_constant)
    if not isinstance(data, dict) or set(data) != {"claim", "cv_text"}:
        raise ValueError("Invalid input")
    claim, cv_text = data["claim"], data["cv_text"]
    if not isinstance(claim, dict) or set(claim) != {"item_id", "claim_token", "kind", "candidate_id", "job_id", "client_id", "actor_id", "session_id", "fixture"}:
        raise ValueError("Invalid claim")
    for key in ("item_id", "claim_token"):
        if str(UUID(claim[key])) != claim[key]:
            raise ValueError("Invalid claim identifier")
    validate_fixture_binding(claim)
    if claim["kind"] == "hunt":
        if cv_text is not None:
            raise ValueError("Unexpected CV text")
    else:
        if cv_text is not None and (not isinstance(cv_text, str) or not cv_text.strip() or len(cv_text) > 10000):
            raise ValueError("Invalid CV text")
        digest = claim["fixture"].get("cv_sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid CV digest")
    build_fixture_result(claim, cv_text)


def main():
    if len(sys.argv) != 2:
        print("Usage: python scripts/check_fictional_assessment_fixture.py <private-fictional-json>", file=sys.stderr)
        return 2
    try:
        preflight(sys.argv[1])
    except Exception:
        # Do not print source content, file paths, exceptions or identifiers.
        print("FAIL: fictional fixture preflight; inspect the private input locally.", file=sys.stderr)
        return 1
    print("PASS: fictional fixture materialization preflight (offline; authorization and Storage not checked).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
