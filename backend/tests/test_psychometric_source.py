"""Structural tests for fictional-only source fixtures, never real candidates."""
import json
from pathlib import Path


def test_demo_layers_are_explicitly_fictional_and_have_expected_shape():
    source = json.loads((Path(__file__).resolve().parents[1] / "psychometric_demo_source.json").read_text())
    assert "FICTIONAL DEMONSTRATION ONLY" in source["source"]
    assert "never be used for a hiring decision" in source["source_note"]
    assert {layer["layer"] for layer in source["layers"]} == {"foundation", "management", "executive"}
    for layer in source["layers"]:
        items = layer["items"]
        assert len(items) == 23 and len({item["id"] for item in items}) == 23
        assert [sum(item["part"] == part for item in items) for part in "ABC"] == [10, 10, 3]
        assert {item["pattern"] for item in items if item["part"] == "B"} == {"Demo Judge", *(f"Demo pattern {n}" for n in range(1, 10))}
        for item in items:
            assert "Fictional demonstration" in item["stem"]
            if item["part"] == "A":
                assert item["dimension"].startswith("Demo ")
                assert {option["id"] for option in item["options"]} == {"A", "B", "C", "D"}
                assert all(option["text"].startswith("Demonstration ") and type(option["score"]) is int and 1 <= option["score"] <= 4 for option in item["options"])
