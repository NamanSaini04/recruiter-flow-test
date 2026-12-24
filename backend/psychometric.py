"""Documented, advisory psychometric scoring; no model or candidate inference.

The uploaded AI by AI specification is the sole source of these items and keys.
The published one-item-per-pattern screen is indicative and is not validated.
"""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import os
import stat
from pathlib import Path
from assessment_runtime import is_isolated_assessment_runtime

# Version identifiers and checksums are append-only. The original source bank
# is never stored in the public repository. It can be explicitly mounted from
# outside this checkout into an isolated local development runtime only.
_DEMO_VERSION = "fictional-demo-v1"
_PRIVATE_VERSION = "ai-by-ai-2026-12-v1"
_SOURCE_FILES = {
    "fictional-demo-v1": ("psychometric_demo_source.json", "81ec87aef065e136862c96f0476959728bd95e2f7a523296c46fd0fc96ba9cf1"),
}
_PRIVATE_DIGESTS = {"ai-by-ai-2026-12-v1": "2a8a8697cc082a749d0866f6f296ce929c9207c761359f846148aafaa0f5c02f"}
_VALIDITY = {"fictional-demo-v1": "Fictional demonstration only; not validated; not for hiring",
             "ai-by-ai-2026-12-v1": "Indicative; not validated"}
_SOURCE_KIND = {"fictional-demo-v1": "fictional_demo", "ai-by-ai-2026-12-v1": "authorized_private"}


def _verified_source(path, digest):
    content = path.read_bytes()
    if len(content) > 1_000_000 or hashlib.sha256(content).hexdigest() != digest:
        raise RuntimeError("A registered psychometric source version is unavailable or modified")
    return json.loads(content)


def _verified_private_source(path, digest):
    """Load only an owner-private regular file from an owner-private folder."""
    try:
        if not path.is_absolute() or path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Unsafe private source")
        if path.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Unsafe private source")
        directory = path.parent.stat(follow_symlinks=False)
        if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or directory.st_mode & 0o077:
            raise ValueError("Unsafe private source")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("Unsafe private source")
            content = source.read(1_000_001)
        if len(content) > 1_000_000 or hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Invalid private source")
        return json.loads(content)
    except (OSError, ValueError, TypeError):
        raise RuntimeError("Psychometric private source is unavailable") from None


def _load_sources():
    loaded = {version: _verified_source(Path(__file__).with_name(name), digest)
              for version, (name, digest) in _SOURCE_FILES.items()}
    private_directory = os.getenv("PSYCHOMETRIC_PRIVATE_SOURCE_DIR", "")
    isolated = (os.getenv("PSYCHOMETRIC_DEV_ENABLED") == "true" and
                is_isolated_assessment_runtime(os.getenv("SUPABASE_URL", ""), os.getenv("FRONTEND_ORIGIN", "")))
    if private_directory and isolated:
        directory = Path(private_directory)
        if not directory.is_absolute() or directory.is_symlink():
            raise RuntimeError("Psychometric private source is unavailable")
        for version, digest in _PRIVATE_DIGESTS.items():
            path = directory / (version + ".json")
            if path.exists() or path.is_symlink():
                loaded[version] = _verified_private_source(path, digest)
        selected = os.getenv("PSYCHOMETRIC_PRIVATE_SOURCE_VERSION", _PRIVATE_VERSION)
        if selected not in _PRIVATE_DIGESTS or selected not in loaded:
            raise RuntimeError("Psychometric private source is unavailable")
    return loaded


SOURCES = _load_sources()
_selected_private_version = os.getenv("PSYCHOMETRIC_PRIVATE_SOURCE_VERSION", _PRIVATE_VERSION)
CURRENT_SOURCE_VERSION = (_selected_private_version if _selected_private_version in SOURCES
                          and _selected_private_version in _PRIVATE_DIGESTS else _DEMO_VERSION)


def source_kind(source_version):
    if source_version not in SOURCES:
        raise ValueError("Assessment source version unavailable")
    return _SOURCE_KIND[source_version]


def source_template(layer, kind, source_version=None):
    if source_version is None:
        source_version = CURRENT_SOURCE_VERSION
    if kind not in {"leadership", "saboteur", "integrated"}:
        raise ValueError("Unsupported assessment kind")
    source = SOURCES.get(source_version)
    if source is None:
        raise ValueError("Unsupported assessment source version")
    match = next((x for x in source["layers"] if x["layer"] == layer), None)
    if match is None:
        raise ValueError("Unsupported assessment layer")
    parts = {"leadership": {"A", "C"}, "saboteur": {"B", "C"}, "integrated": {"A", "B", "C"}}[kind]
    return {"source_version": source_version, "title": match["title"], "layer": layer,
            "items": deepcopy([x for x in match["items"] if x["part"] in parts])}


def validate_source_template(spec):
    if not isinstance(spec, dict) or not isinstance(spec.get("layer"), str):
        raise ValueError("Invalid assessment template")
    for kind in ("integrated", "leadership", "saboteur"):
        if source_template(spec["layer"], kind, spec.get("source_version")) == spec:
            return kind
    raise ValueError("Assessment template differs from the authorized source")


def validate_presentation(spec, presentation):
    """Allowlisted public presentation must be an exact permutation of source."""
    validate_source_template(spec)
    if not isinstance(presentation, list) or len(presentation) != len(spec["items"]):
        raise ValueError("Invalid presentation")
    source = {i["id"]: i for i in spec["items"]}
    if len(source) != len(spec["items"]):
        raise ValueError("Duplicate source item")
    ids = set()
    for item in presentation:
        if not isinstance(item, dict) or item.get("id") not in source or item["id"] in ids:
            raise ValueError("Invalid presentation item")
        ids.add(item["id"])
        original = source[item["id"]]
        allowed = {"id", "part", "stem", "options"} if original["part"] == "A" else {"id", "part", "stem"}
        if set(item) != allowed or item["part"] != original["part"] or item["stem"] != original["stem"]:
            raise ValueError("Invalid public item")
        if original["part"] == "A":
            options = item["options"]
            if not isinstance(options, list) or len(options) != len(original["options"]):
                raise ValueError("Invalid public options")
            expected = {o["id"]: o["text"] for o in original["options"]}
            if len({o.get("id") for o in options if isinstance(o, dict)}) != len(expected):
                raise ValueError("Duplicate public option")
            for option in options:
                if not isinstance(option, dict) or set(option) != {"id", "text"} or expected.get(option["id"]) != option["text"]:
                    raise ValueError("Invalid public option")
    return deepcopy(presentation)


def validate_responses(spec, responses):
    validate_source_template(spec)
    if not isinstance(responses, list) or len(responses) != len(spec["items"]):
        raise ValueError("Every question must have one response")
    answers = {}
    for response in responses:
        if not isinstance(response, dict) or set(response) != {"item_id", "value"} or not isinstance(response["item_id"], str) or response["item_id"] in answers:
            raise ValueError("Invalid response")
        answers[response["item_id"]] = response["value"]
    ordered = []
    for item in spec["items"]:
        if item["id"] not in answers:
            raise ValueError("Missing response")
        value = answers[item["id"]]
        if item["part"] == "A":
            if not isinstance(value, str) or value not in {o["id"] for o in item["options"]}:
                raise ValueError("Invalid selected option")
        elif item["part"] == "B":
            if type(value) is not int or not 1 <= value <= 5:
                raise ValueError("Invalid rating")
        else:
            if not isinstance(value, str) or not value.strip() or len(value) > 2000:
                raise ValueError("Invalid reflection")
        ordered.append({"item_id": item["id"], "value": value})
    return ordered


def _decimal(value):
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _intensity(n):
    return {1: "Low", 2: "Low", 3: "Mild", 4: "Moderate", 5: "Strong"}[n]


def score_responses(spec, responses):
    ordered = validate_responses(spec, responses)
    answers = {r["item_id"]: r["value"] for r in ordered}
    dimensions = [{"item_id": item["id"], "dimension": item["dimension"],
                   "score": next(o["score"] for o in item["options"] if o["id"] == answers[item["id"]])}
                  for item in spec["items"] if item["part"] == "A"]
    leadership = None
    if dimensions:
        if len(dimensions) != 10:
            raise ValueError("Incomplete core assessment")
        raw = sum(d["score"] for d in dimensions)
        exact_index = Decimal(raw - 10) * Decimal(100) / Decimal(30)
        band = "Strong" if exact_index >= 80 else "Solid" if exact_index >= 60 else "Developing" if exact_index >= 40 else "Concern"
        leadership = {"raw_score": raw, "core_index": _decimal(exact_index),
                      "comparison_index": _decimal(exact_index / Decimal(10)), "band": band,
                      "dimensions": dimensions}
    ratings = [{"pattern": item["pattern"], "rating": answers[item["id"]], "band": _intensity(answers[item["id"]])}
               for item in spec["items"] if item["part"] == "B"]
    saboteur = None
    if ratings:
        if len(ratings) != 10 or len({r["pattern"] for r in ratings}) != 10:
            raise ValueError("Incomplete pattern assessment")
        judge_name = "Demo Judge" if source_kind(spec["source_version"]) == "fictional_demo" else "Judge"
        judge = next((r for r in ratings if r["pattern"] == judge_name), None)
        if not judge:
            raise ValueError("Missing Judge item")
        others = sorted((r for r in ratings if r["pattern"] != judge_name), key=lambda r: (-r["rating"], r["pattern"]))
        no_dominant = others[0]["rating"] <= 3
        ties = not no_dominant and (others[0]["rating"] == others[1]["rating"] or others[1]["rating"] == others[2]["rating"])
        saboteur = {"judge": {"rating": judge["rating"], "band": judge["band"]},
                    "patterns": ratings, "top_patterns": [] if ties or no_dominant else [x["pattern"] for x in others[:2]],
                    "ties_unresolved": ties, "no_dominant_pattern": no_dominant, "confidence": "Indicative"}
    return {"schema_version": 1, "source": SOURCES[spec["source_version"]]["source"], "source_version": spec["source_version"], "layer": spec["layer"], "validity": _VALIDITY[spec["source_version"]],
            "leadership": leadership, "saboteur": saboteur}
