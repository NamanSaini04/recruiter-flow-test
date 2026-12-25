"""Fictional CV containers; no network or personal records."""
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from backend.candidate_cv_format import MAX_CV_BYTES, validate_cv


def docx_bytes():
    doc = Document()
    doc.add_paragraph('Fictional work evidence.')
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def rewrite_docx(original, add=None, modify=None):
    out = BytesIO()
    with ZipFile(BytesIO(original)) as source, ZipFile(out, 'w', ZIP_DEFLATED) as target:
        for entry in source.infolist():
            content = source.read(entry.filename)
            if modify and entry.filename == modify[0]: content = modify[1](content)
            target.writestr(entry.filename, content)
        if add: target.writestr(add[0], add[1])
    return out.getvalue()


def test_fictional_pdf_and_docx_are_accepted():
    validate_cv(b'%PDF-1.4\nFictional\n%%EOF', 'pdf')
    validate_cv(docx_bytes(), 'docx')


@pytest.mark.parametrize('name,content', [
    ('word/vbaProject.bin', b'fictional macro'),
    ('word/embeddings/object.xml', b'<object/>'),
    ('../escape', b'fictional'),
    ('word/big.xml', b'x' * (20 * 1024 * 1024 + 1)),
])
def test_unsafe_word_containers_are_rejected(name, content):
    with pytest.raises(ValueError): validate_cv(rewrite_docx(docx_bytes(), add=(name,content)), 'docx')


def test_external_relationships_and_macro_types_are_rejected():
    original = docx_bytes()
    external = lambda data: data.replace(b'</Relationships>', b'<Relationship Id="fake" Type="fake" Target="https://example.test/" TargetMode="External"/></Relationships>')
    with pytest.raises(ValueError): validate_cv(rewrite_docx(original, modify=('word/_rels/document.xml.rels',external)), 'docx')
    macro = lambda data: data.replace(b'</Types>', b'<Override PartName="/word/fake.xml" ContentType="application/vnd.ms-word.document.macroEnabled.main+xml"/></Types>')
    with pytest.raises(ValueError): validate_cv(rewrite_docx(original, modify=('[Content_Types].xml',macro)), 'docx')
    utf16 = lambda data: macro(data).decode('utf-8').replace('encoding="UTF-8"', 'encoding="UTF-16"').encode('utf-16')
    with pytest.raises(ValueError): validate_cv(rewrite_docx(original, modify=('[Content_Types].xml',utf16)), 'docx')


def test_oversized_or_spoofed_files_fail_closed():
    with pytest.raises(ValueError): validate_cv(b'%PDF-' + b'x' * MAX_CV_BYTES, 'pdf')
    with pytest.raises(ValueError): validate_cv(docx_bytes(), 'pdf')
    with pytest.raises(ValueError): validate_cv(b'PK\x03\x04broken', 'docx')
