"""Isolated, fictional-fixture-only assessment worker.

Run as a separate local process. There is deliberately no live AI client or
provider selection here. The database owns leases, reservations and fencing.
"""
import hashlib
import os
import time
from uuid import UUID, uuid4

import httpx

from assessment_runtime import is_isolated_assessment_runtime
from candidate_applications import CandidateAnswer, candidate_service_headers, download_candidate_cv
from candidate_assessment import calculate_framework_score
from candidate_assessment_generator import (CandidateAssessmentDraft, build_assessment_evidence_catalog,
                                            materialize_assessment, source_excerpts)
from candidate_assessment_result import validate_assessment_sources
from candidate_cv import extract_candidate_cv_text
from candidate_cv_format import MAX_CV_BYTES
from candidate_input_minimizer import build_local_evidence_inventory
from competency_framework import CompetencyFramework
from hunt_assessment import EVIDENCE_SOURCE, normalize_hunt_evidence, validate_hunt_assessment
from screening_questionnaire import ScreeningQuestionnaire

MODEL = "fictional-mock-only"


class WorkerUnavailable(Exception):
    pass


class WorkerRPCError(WorkerUnavailable):
    def __init__(self, status):
        self.status = status


def validate_fixture_binding(claim):
    """Check consistency of the DB-authorized claim; this is not authorization."""
    try:
        for key in ("candidate_id", "job_id", "client_id", "actor_id", "session_id"):
            if str(UUID(claim[key])) != claim[key]:
                raise ValueError("Invalid fixture binding.")
        source = claim["fixture"]["source_snapshot"]
        context = claim["fixture"]["context_snapshot"]
        if source["id"] != claim["candidate_id"] or source["job_id"] != claim["job_id"]:
            raise ValueError("Invalid fixture binding.")
        if claim["kind"] == "hunt":
            if (context["id"] != claim["job_id"] or context["client_id"] != claim["client_id"]
                    or context["owner_id"] != claim["actor_id"] or context["status"] != "Active"):
                raise ValueError("Invalid fixture binding.")
        elif claim["kind"] == "apply":
            if (context["application_id"] != claim["candidate_id"]
                    or context["screening_revision"] != source["screening_revision"]):
                raise ValueError("Invalid fixture binding.")
        else:
            raise ValueError("Invalid fixture binding.")
    except (KeyError, TypeError, AttributeError):
        raise ValueError("Invalid fixture binding.") from None


def validate_mock_inventory(result, framework, source_texts):
    """Check a local-only neutral inventory; exact citations remain private."""
    slots = {item.name: index for index, item in enumerate(framework.competencies, 1)}
    records = []
    for competency in result.competencies:
        for evidence in competency.evidence:
            key = (evidence.source, evidence.question_id)
            if key not in source_texts:
                raise ValueError("Evidence source unavailable.")
            records.append({"source": evidence.source, "competency_slot": slots[competency.competency_name],
                            "question_id": evidence.question_id, "source_text": source_texts[key], "quote": evidence.quote})
    if not records:
        return
    inventory, citations = build_local_evidence_inventory(records, fictional_unverified=True)
    if len(inventory.evidence) != len(records) or len(citations) != len(records):
        raise ValueError("Invalid local evidence inventory.")
    for entry, record in zip(inventory.evidence, records):
        if (entry.source != record["source"] or entry.competency_slot != record["competency_slot"]
                or citations.get(entry.evidence_id) != {"source": record["source"],
                    "question_id": record["question_id"], "quote": record["quote"]}):
            raise ValueError("Invalid local evidence inventory.")


def require_worker_runtime():
    base = os.getenv("SUPABASE_URL", "").rstrip("/")
    origin = os.getenv("FRONTEND_ORIGIN", "")
    if (os.getenv("BULK_ASSESSMENT_FIXTURES_ENABLED") != "true"
            or not is_isolated_assessment_runtime(base, origin)):
        raise WorkerUnavailable("Fictional bulk assessment is unavailable.")
    return base


def rpc(name, payload):
    base = require_worker_runtime()
    try:
        response = httpx.post(base + "/rest/v1/rpc/" + name, headers=candidate_service_headers(),
                              json=payload, timeout=15, follow_redirects=False, trust_env=False)
        if not response.is_success:
            raise WorkerRPCError(response.status_code)
        return response.json()
    except (httpx.RequestError, ValueError) as exc:
        raise WorkerUnavailable("Database operation could not be confirmed.") from exc


def _download_fixture_cv(claim):
    fixture = claim["fixture"]
    source = fixture["source_snapshot"]
    candidate_id = UUID(claim["candidate_id"])
    path = source.get("cv_object_path")
    if (source["id"] != str(candidate_id) or source["job_id"] != claim["job_id"]
            or path not in (f"{candidate_id}/cv.pdf", f"{candidate_id}/cv.docx")
            or type(source["cv_size_bytes"]) is not int
            or not 1 <= source["cv_size_bytes"] <= MAX_CV_BYTES):
        raise ValueError("Invalid fixture source.")
    args = (require_worker_runtime(), candidate_service_headers(), candidate_id, source["cv_size_bytes"])
    content = download_candidate_cv(*args) if path.endswith(".pdf") else download_candidate_cv(*args, cv_format="docx")
    digest = fixture["cv_sha256"]
    if not isinstance(digest, str) or len(digest) != 64 or hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("Fictional fixture CV differs from registration.")
    extracted = extract_candidate_cv_text(content)
    if not isinstance(extracted, dict) or set(extracted) != {"status", "text"}:
        raise ValueError("Invalid fictional CV extraction.")
    if extracted["status"] == "available":
        text = extracted["text"]
        if not isinstance(text, str) or not text.strip() or len(text) > 10000:
            raise ValueError("Invalid fictional CV text.")
    elif extracted["status"] == "unavailable" and extracted["text"] is None:
        text = None
    else:
        raise ValueError("Invalid fictional CV extraction.")
    return content, text


def build_fixture_result(claim, cv_text=None):
    """Materialize a DB-admin-registered mock using the existing validators."""
    fixture = claim["fixture"]
    draft = CandidateAssessmentDraft.model_validate(fixture["mock_draft"])
    if claim["kind"] == "hunt":
        evidence = normalize_hunt_evidence(fixture["evidence_text"])
        if evidence != fixture["evidence_text"]:
            raise ValueError("Non-canonical fictional evidence.")
        framework = CompetencyFramework.model_validate(fixture["context_snapshot"]["competency_framework"])
        catalog = {f"RECRUITER_{i:03d}": {"source": EVIDENCE_SOURCE, "question_id": None,
                   "competency_name": None, "quote": excerpt}
                   for i, excerpt in enumerate(source_excerpts(evidence), 1)}
        result = materialize_assessment(draft, catalog)
        validate_hunt_assessment(result, framework, evidence)
        source_texts = {(EVIDENCE_SOURCE, None): evidence}
    elif claim["kind"] == "apply":
        context = fixture["context_snapshot"]
        source = fixture["source_snapshot"]
        framework = CompetencyFramework.model_validate(context["competency_framework"])
        questionnaire = ScreeningQuestionnaire.model_validate(context["screening_questionnaire"])
        answers = [CandidateAnswer.model_validate(a) for a in source["answers"]]
        catalog, _, _ = build_assessment_evidence_catalog(framework, questionnaire, answers, cv_text)
        result = materialize_assessment(draft, catalog)
        validate_assessment_sources(result, framework, questionnaire, answers, cv_text)
        source_texts = {("screening", answer.question_id): answer.answer for answer in answers}
        if cv_text is not None:
            source_texts[("cv", None)] = cv_text
    else:
        raise ValueError("Invalid fictional fixture kind.")
    validate_mock_inventory(result, framework, source_texts)
    scores = {item.competency_name: item.score for item in result.competencies}
    if result.model_dump(mode="json") != fixture["expected_result"]:
        raise ValueError("Fictional mock result does not match its registered fixture.")
    return result, calculate_framework_score(framework, scores)


def process_claim(claim):
    """A dispatch fence is never cleared after an uncertain database call."""
    item_id = str(UUID(claim["item_id"]))
    claim_token = str(UUID(claim["claim_token"]))
    fence = {"p_item_id": item_id, "p_claim_token": claim_token}
    if claim.get("kind") == "hunt" and os.getenv("HUNT_ENABLED") != "true":
        rpc("release_bulk_assessment_claim", fence)
        return "throttled"
    dispatched = False
    begin_attempted = False
    try:
        validate_fixture_binding(claim)
        cv_bytes, cv_text = (None, None)
        if claim["kind"] == "apply":
            cv_bytes, cv_text = _download_fixture_cv(claim)
        result, weighted = build_fixture_result(claim, cv_text)
        if claim["kind"] == "hunt" and os.getenv("HUNT_ENABLED") != "true":
            rpc("release_bulk_assessment_claim", fence)
            return "throttled"
        begin_attempted = True
        reservation = rpc("dispatch_bulk_assessment", fence)
        dispatched = True
        if (reservation["item_id"] != item_id or reservation["kind"] != claim["kind"]
                or reservation["candidate_id"] != claim["candidate_id"]
                or reservation["client_id"] != claim["client_id"] or reservation["job_id"] != claim["job_id"]
                or reservation["actor_id"] != claim["actor_id"] or reservation["session_id"] != claim["session_id"]
                or reservation["competency_framework"] != claim["fixture"]["context_snapshot"]["competency_framework"]
                or reservation["competency_revision"] != claim["fixture"]["context_snapshot"]["competency_revision"]
                or reservation["source_snapshot"] != claim["fixture"]["source_snapshot"]
                or reservation["context_snapshot"] != claim["fixture"]["context_snapshot"]
                or reservation["mock_draft"] != claim["fixture"]["mock_draft"]):
            raise ValueError("Fictional reservation changed.")
        if claim["kind"] == "hunt":
            if os.getenv("HUNT_ENABLED") != "true":
                raise WorkerUnavailable("HUNT functionality is unavailable.")
            if reservation["evidence_text"] != claim["fixture"]["evidence_text"]:
                raise ValueError("Fictional evidence changed.")
            saved = rpc("finalize_hunt_assessment", {"p_request_id": item_id,
                "p_recruiter_id": claim["actor_id"], "p_session_id": claim["session_id"],
                "p_model_id": MODEL, "p_rubric_version": "v1", "p_assessment_result": result.model_dump(mode="json")})
        else:
            if (reservation["screening_revision"] != claim["fixture"]["context_snapshot"]["screening_revision"]
                    or reservation["cv_sha256"] != claim["fixture"]["cv_sha256"]):
                raise ValueError("Fictional APPLY reservation changed.")
            latest_cv, _ = _download_fixture_cv(claim)
            if latest_cv != cv_bytes:
                raise ValueError("Fictional CV changed.")
            saved = rpc("finalize_recruiter_application_assessment", {"p_assessment_id": item_id,
                "p_client_id": claim["client_id"], "p_job_id": claim["job_id"],
                "p_application_id": claim["candidate_id"], "p_recruiter_id": claim["actor_id"],
                "p_session_id": claim["session_id"], "p_expected_competency_revision": reservation["competency_revision"],
                "p_expected_screening_revision": reservation["screening_revision"], "p_model_id": MODEL,
                "p_rubric_version": "v1", "p_assessment_result": result.model_dump(mode="json"),
                "p_cv_text_available": cv_text is not None})
            if isinstance(saved, list) and len(saved) == 1:
                saved = saved[0]
        if (not isinstance(saved, dict) or saved.get("id") != item_id or saved.get("model_id") != MODEL
                or saved.get("assessment_result") != result.model_dump(mode="json")
                or saved.get("overall_score") != weighted["score"] or saved.get("coverage") != weighted["coverage"]):
            raise ValueError("Saved fictional assessment could not be confirmed.")
        rpc("finish_bulk_assessment", {**fence, "p_outcome": "completed", "p_assessment_id": item_id})
    except WorkerRPCError as exc:
        if begin_attempted and not dispatched and exc.status == 429:
            rpc("release_bulk_assessment_claim", fence)
            return "throttled"
        elif begin_attempted and not dispatched and exc.status in (401, 403, 404, 409, 422):
            rpc("finish_bulk_assessment", {**fence, "p_outcome": "failed", "p_assessment_id": None})
        elif not begin_attempted:
            rpc("finish_bulk_assessment", {**fence, "p_outcome": "failed", "p_assessment_id": None})
        # Any other begin error or post-fence error can be ambiguous: keep it fenced.
    except Exception:
        if not begin_attempted:
            try:
                rpc("finish_bulk_assessment", {**fence, "p_outcome": "failed", "p_assessment_id": None})
            except Exception:
                pass
        # Do not log candidate data or credentials and do not redispatch.


def run_worker():
    require_worker_runtime()
    worker_id = str(uuid4())
    while True:
        try:
            rpc("reconcile_bulk_assessments", {})
            claim = rpc("claim_bulk_assessment", {"p_worker_id": worker_id})
            if claim is not None:
                if process_claim(claim) == "throttled":
                    time.sleep(2)
            else:
                time.sleep(2)
        except Exception:
            # Transport and malformed-response failures do not expose candidate
            # contents to logs, and must not stop later recovery polling.
            time.sleep(2)


if __name__ == "__main__":
    run_worker()
