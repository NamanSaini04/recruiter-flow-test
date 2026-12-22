from jd_parser import JDParseError, extract_jd


def extract_candidate_cv_text(data):
    """Extract text from a candidate's PDF CV."""

    if not isinstance(data, bytes):
        raise ValueError("CV data must be bytes.")

    try:
        text = extract_jd(
            "candidate-cv.pdf",
            data,
        )

    except JDParseError:
        return {
            "status": "unavailable",
            "text": None,
        }

    return {
        "status": "available",
        "text": text,
    }