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


def _append_bounded_text(parts, text, length):
    # Match extract_jd's existing normalized nonblank-line representation.
    # Stop retaining text as soon as its final normalized length is excessive.
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        length += len(line) + bool(parts)
        if length > MAX_CHARACTERS:
            raise JDParseError("Job description exceeds 10,000 characters.")
        parts.append(line)
    return length


def extract_pdf(data):
    from pypdf import apply_configuration, get_configuration

    if not data.startswith(b"%PDF-"):
        raise JDParseError("Invalid PDF file.")

    # Configure decoding before constructing the reader. Scope settings to
    # this extraction, preserve stricter caller settings, and restore on exit.
    current = get_configuration()
    caps = {
        name: MAX_DOCUMENT_SIZE
        for name in (
            "maximum_declared_stream_length",
            "array_based_stream_maximum_output_length",
            "zlib_maximum_output_length",
            "lzw_maximum_output_length",
            "run_length_maximum_output_length",
            "brotli_maximum_output_length",
            "jbig2_maximum_output_length",
            "image_maximum_buffer_size",
        )
    }
    # ASCII85 has a dedicated output cap in newer pypdf releases.
    if hasattr(current, "ascii85_maximum_output_length"):
        caps["ascii85_maximum_output_length"] = MAX_DOCUMENT_SIZE
    caps["stream_decoding_work_maximum_length"] = 4 * MAX_DOCUMENT_SIZE
    limits = {name: min(getattr(current, name), cap) for name, cap in caps.items()}

    with apply_configuration(**limits):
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
        text_length = 0
        decoded_bytes = 0

        for page in reader.pages:
            contents = page.get_contents()

            if contents is not None:
                page_bytes = len(contents.get_data())
                if page_bytes > MAX_DOCUMENT_SIZE:
                    raise JDParseError("PDF page content is too large.")
                decoded_bytes += page_bytes
                if decoded_bytes > MAX_DOCUMENT_SIZE:
                    raise JDParseError("PDF total page content is too large.")

            text_length = _append_bounded_text(
                parts, page.extract_text() or "", text_length
            )

        return "\n".join(parts)


def extract_docx(data):
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()

        if len(entries) > 500:
            raise JDParseError("Word document is too complex.")

        if sum(entry.file_size for entry in entries) > MAX_DOCUMENT_SIZE:
            raise JDParseError("Word document is too large.")

        names = [entry.filename for entry in entries]
        if len(set(names)) != len(names):
            raise JDParseError("Word document has duplicate archive entries.")
        if any(entry.flag_bits & 1 for entry in entries):
            raise JDParseError("Encrypted Word document parts are not supported.")

        if "word/document.xml" not in names:
            raise JDParseError("Invalid Word document.")

    document = Document(BytesIO(data))
    parts = []
    text_length = 0

    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            text_length = _append_bounded_text(parts, block.text, text_length)
        else:
            for row in block.rows:
                text_length = _append_bounded_text(
                    parts, " | ".join(cell.text for cell in row.cells), text_length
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