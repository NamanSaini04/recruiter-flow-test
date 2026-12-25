from jd_parser import JDParseError, extract_jd, extract_pdf, extract_docx
from candidate_cv_format import MAX_CV_BYTES, validate_cv


def extract_candidate_cv_text(data):
    """Extract bounded text from a PDF or supported DOCX CV."""

    if not isinstance(data, bytes):
        raise ValueError("CV data must be bytes.")

    try:
        if len(data) > MAX_CV_BYTES:
            raise JDParseError("CV is too large.")
        if data.startswith(b"%PDF-") and len(data) <= 5 * 1024 * 1024:
            text = extract_jd("candidate-cv.pdf", data)
        else:
            fmt = "pdf" if data.startswith(b"%PDF-") else "docx"
            validate_cv(data, fmt)
            text = extract_pdf(data) if fmt == "pdf" else extract_docx(data)
            if not text.strip():
                raise JDParseError("No readable text.")

    except Exception:
        return {
            "status": "unavailable",
            "text": None,
        }

    return {
        "status": "available",
        "text": text,
    }
