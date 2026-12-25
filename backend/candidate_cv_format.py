"""Bounded CV format validation. DOCX only: legacy and macro-enabled Word files are unsupported."""
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from xml.etree import ElementTree

from docx import Document

PDF_MIME = 'application/pdf'
DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
MAX_CV_BYTES = 10 * 1024 * 1024
MAX_EXPANDED_BYTES = 20 * 1024 * 1024


def validate_cv(data, fmt):
    if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_CV_BYTES:
        raise ValueError('Invalid CV.')
    if fmt == 'pdf':
        if not data.startswith(b'%PDF-') or b'%%EOF' not in data[-2048:]:
            raise ValueError('Invalid CV.')
        return
    if fmt != 'docx':
        raise ValueError('Invalid CV.')
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if (not entries or len(entries) > 500 or len(set(names)) != len(names)
                    or sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES
                    or '[Content_Types].xml' not in names or 'word/document.xml' not in names):
                raise ValueError('Invalid CV.')
            for entry in entries:
                path = PurePosixPath(entry.filename)
                lower = entry.filename.lower()
                if (path.is_absolute() or '..' in path.parts or '\\' in entry.filename or '\x00' in entry.filename
                        or entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or lower.endswith('.bin') or lower.startswith('word/embeddings/')
                        or entry.file_size > 10 * 1024 * 1024):
                    raise ValueError('Invalid CV.')
                if lower.endswith('.rels') or lower == '[content_types].xml':
                    if entry.file_size > 1024 * 1024:
                        raise ValueError('Invalid CV.')
                    content = archive.read(entry)
                    # Cover UTF-16/32 XML as well as UTF-8 before parsing.
                    compact = content.replace(b'\x00', b'').upper()
                    if b'<!DOCTYPE' in compact or b'<!ENTITY' in compact:
                        raise ValueError('Invalid CV.')
                    root = ElementTree.fromstring(content)
                    if lower == '[content_types].xml' and any('macroenabled' in value.lower() for item in root.iter() for value in item.attrib.values()):
                        raise ValueError('Invalid CV.')
                    if any(item.attrib.get('TargetMode', '').lower() == 'external' for item in root.iter()):
                        raise ValueError('Invalid CV.')
        Document(BytesIO(data))
    except Exception:
        raise ValueError('Invalid CV.') from None
