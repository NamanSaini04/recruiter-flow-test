"""Offline fictional fixtures; no database, provider or credentials."""
import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

from test_bulk_assessment import APPLY_RESULT, CANDIDATE, FRAMEWORK, JOB, TEXT, hunt_claim

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check_fictional_assessment_fixture.py"


def run(path):
    return subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, timeout=10)


def test_fictional_hunt_preflight_and_redacted_failure(tmp_path):
    data = {"claim": hunt_claim(), "cv_text": None}
    path = tmp_path / "fictional.json"
    path.write_text(json.dumps(data))
    result = run(path)
    assert result.returncode == 0 and "authorization and Storage not checked" in result.stdout
    bad = deepcopy(data)
    bad["claim"]["fixture"]["expected_result"]["competencies"][0]["score"] = 99
    path.write_text(json.dumps(bad))
    result = run(path)
    assert result.returncode == 1 and "FAIL" in result.stderr
    assert data["claim"]["fixture"]["evidence_text"] not in result.stderr
    assert str(path) not in result.stderr


def test_preflight_rejects_extra_fields_duplicate_keys_and_oversize(tmp_path):
    path = tmp_path / "fictional.json"
    path.write_text(json.dumps({"claim": hunt_claim(), "cv_text": None, "credential": "do-not-print"}))
    assert run(path).returncode == 1
    path.write_text('{"claim":{},"claim":{},"cv_text":null}')
    assert run(path).returncode == 1
    path.write_bytes(b" " * (1024 * 1024 + 1))
    assert run(path).returncode == 1


def test_fictional_apply_preflight_checks_screening_evidence_and_digest_shape(tmp_path):
    claim = hunt_claim()
    claim["kind"] = "apply"
    claim["fixture"] = {
        "source_snapshot": {"id": CANDIDATE, "job_id": JOB, "screening_revision": 1, "answers": [{"question_id": 1, "answer": TEXT}]},
        "context_snapshot": {"application_id": CANDIDATE, "screening_revision": 1, "competency_revision": 1, "competency_framework": FRAMEWORK,
            "screening_questionnaire": {"questions": [{"competency_name": "Python", "question": "What did you build?", "evaluation_guidance": "Review evidence."}]}},
        "expected_result": APPLY_RESULT, "mock_draft": {"competencies": [{"competency_name": "Python", "score": 70,
            "evidence_ids": ["Q01_001"], "rationale": "Fictional evidence.", "missing_evidence": []}]}, "cv_sha256": "a" * 64}
    path = tmp_path / "fictional-apply.json"
    path.write_text(json.dumps({"claim": claim, "cv_text": None}))
    assert run(path).returncode == 0
    claim["fixture"]["cv_sha256"] = "invalid"
    path.write_text(json.dumps({"claim": claim, "cv_text": None}))
    assert run(path).returncode == 1
