"""Fail closed until candidate-model input minimization is verified.

Free-form CVs, screening answers, HUNT evidence and requisition text can contain
identifying or protected information. No environment flag enables their model
dispatch. The fictional, mock-only bulk worker does not call this guard or a
provider and remains separate from the live single-candidate generators.
"""


class CandidatePrivacyUnavailable(RuntimeError):
    """Candidate provider dispatch is unavailable pending privacy safeguards."""


def require_verified_candidate_inputs():
    """Deny candidate-model dispatch until a verified safe input path exists."""
    raise CandidatePrivacyUnavailable("Candidate assessment generation is unavailable pending input privacy safeguards.")
