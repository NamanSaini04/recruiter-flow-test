"""Extract the supplied December 2026 question bank to a *private* path.

This is a local provisioning utility, not a verification runner. The destination
must be outside this repository and in an existing directory with mode 0700.
It never prints the questions, answers or keys and refuses to overwrite files.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

SOURCE_VERSION = "ai-by-ai-2026-12-v1"
SOURCE_SHA256 = "2a8a8697cc082a749d0866f6f296ce929c9207c761359f846148aafaa0f5c02f"


def extract(doc_path):
    doc = Document(doc_path)
    layers = {str(i): {"layer": name, "title": name.title(), "items": []} for i, name in [(1, "foundation"), (2, "management"), (3, "executive")]}
    current = None
    current_layer = None
    for element in doc.element.body:
        if element.tag == qn("w:p"):
            text = Paragraph(element, doc).text.strip()
            match = re.fullmatch(r"(L([123])-A\d{2})\s+(.+)", text)
            if match:
                if current is not None:
                    raise ValueError("Incomplete source question")
                current = {"id": match[1], "part": "A", "dimension": match[3], "stem": None, "options": []}
                current_layer = match[2]
            elif current is not None and text and current["stem"] is None:
                current["stem"] = text
        elif element.tag == qn("w:tbl"):
            table = Table(element, doc)
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            if current is not None and current["stem"] is not None:
                if len(rows) != 4 or any(len(row) != 3 for row in rows):
                    raise ValueError("Invalid source options")
                for row in rows:
                    match = re.fullmatch(r"Score ([1-4])", row[2])
                    if not match or row[0] not in ("A", "B", "C", "D") or not row[1]:
                        raise ValueError("Invalid source option")
                    current["options"].append({"id": row[0], "text": row[1], "score": int(match[1])})
                layers[current_layer]["items"].append(current)
                current = None
            elif rows and rows[0][:3] == ["Item", "Statement", "Maps to"]:
                if len(rows) != 11:
                    raise ValueError("Invalid source statement table")
                for row in rows[1:]:
                    match = re.fullmatch(r"L([123])-B\d{2}", row[0])
                    if not match or not row[1] or not row[2] or row[3] != "1 to 5":
                        raise ValueError("Invalid source statement")
                    layers[match[1]]["items"].append({"id": row[0], "part": "B", "stem": row[1], "pattern": row[2]})
            elif rows and rows[0][:2] == ["Item", "Prompt"]:
                if len(rows) != 4:
                    raise ValueError("Invalid source reflection table")
                for row in rows[1:]:
                    match = re.fullmatch(r"L([123])-C\d{2}", row[0])
                    if not match or not row[1]:
                        raise ValueError("Invalid source reflection")
                    layers[match[1]]["items"].append({"id": row[0], "part": "C", "stem": row[1]})
    for layer in layers.values():
        items = layer["items"]
        if [sum(item["part"] == part for item in items) for part in "ABC"] != [10, 10, 3] or len({item["id"] for item in items}) != 23:
            raise ValueError("Incomplete source layer")
    result = {"source": "AIbyAI Psychometric Assessment Document, Anam Irfan, December 2026", "source_note": "Original AI by AI items as stated in the supplied document; one item per saboteur is indicative, not validated.", "layers": list(layers.values())}
    data = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256:
        raise ValueError("Source document does not match the registered edition")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_docx", type=Path)
    parser.add_argument("private_output", type=Path)
    args = parser.parse_args()
    output = args.private_output.expanduser().absolute()
    parent = output.parent.resolve(strict=True)
    repo = Path(__file__).resolve().parents[1]
    if parent == repo or repo in parent.parents:
        raise SystemExit("The assessment source must not be written inside the public repository")
    if not parent.is_dir() or parent.stat().st_mode & 0o077:
        raise SystemExit("The output directory must already exist and be private (mode 0700)")
    data = extract(args.input_docx)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(parent / output.name, flags, 0o600)
    with os.fdopen(fd, "wb") as dest:
        dest.write(data)
    print(f"Provisioned {SOURCE_VERSION} in the private directory; SHA-256 {SOURCE_SHA256}.")


if __name__ == "__main__":
    main()
