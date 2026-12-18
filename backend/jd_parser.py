from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from docx.text.paragraph import Paragraph
from pypdf import PdfReader


MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_DOCUMENT_SIZE = 20 * 1024 * 1024
MAX_PAGES = 20
MAX_CHARACTERS = 10000


class JDParseError(Exception):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


def extract_pdf(data):
    if not data.startswith(b"%PDF-"):
        raise JDParseError("Invalid PDF file.")

    reader = PdfReader(BytesIO(data))

    if reader.is_encrypted:
        raise JDParseError(
            "Password-protected PDFs are not supported."
        )

    if len(reader.pages) > MAX_PAGES:
        raise JDParseError(
            "PDF must contain no more than 20 pages."
        )

    parts = []

    for page in reader.pages:
        contents = page.get_contents()

        if contents is not None:
            if len(contents.get_data()) > MAX_DOCUMENT_SIZE:
                raise JDParseError(
                    "PDF page content is too large."
                )

        parts.append(page.extract_text() or "")

    return "\n".join(parts)


def extract_docx(data):
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()

        if len(entries) > 500:
            raise JDParseError("Word document is too complex.")

        if sum(entry.file_size for entry in entries) > MAX_DOCUMENT_SIZE:
            raise JDParseError("Word document is too large.")

        if "word/document.xml" not in archive.namelist():
            raise JDParseError("Invalid Word document.")

    document = Document(BytesIO(data))
    parts = []

    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            parts.append(block.text)
        else:
            for row in block.rows:
                parts.append(
                    " | ".join(cell.text for cell in row.cells)
                )

    return "\n".join(parts)


def extract_jd(filename, data):
    if not data:
        raise JDParseError("The uploaded file is empty.")

    if len(data) > MAX_FILE_SIZE:
        raise JDParseError(
            "File must not exceed 5 MB.",
            status_code=413,
        )

    extension = Path(filename).suffix.lower()

    try:
        if extension == ".pdf":
            text = extract_pdf(data)

        elif extension == ".docx":
            text = extract_docx(data)

        else:
            raise JDParseError(
                "Only PDF and DOCX files are supported.",
                status_code=415,
            )

    except JDParseError:
        raise

    except Exception as exc:
        raise JDParseError(
            "The document could not be read."
        ) from exc

    text = "\n".join(
        line.strip()
        for line in text.splitlines()
        if line.strip()
    )

    if not text:
        raise JDParseError(
            "No readable text found. Try a text-based document."
        )

    if len(text) > MAX_CHARACTERS:
        raise JDParseError(
            "Job description exceeds 10,000 characters."
        )

    return text