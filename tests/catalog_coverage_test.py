"""The requirements catalog and the tests agree: every rule has a test, every
marker names a rule, and each record is in the conformance catalog's format.
Run: python -m pytest -q"""
import hashlib
import importlib
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from catalog_markers import MARKER_ATTRIBUTE, partly, spec_assert

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "requirements/catalog/services"
FILES = {"hold": CATALOG / "hold.json", "deposit": CATALOG / "deposit.json"}
ID_RE = re.compile(r"^REQ-SERVICES-(HOLD|DEPOSIT)-\d{4}$")
LEVELS = ("MUST", "MUST NOT", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "MAY")
# The record keys of the conformance repository's catalog (requirements/catalog/shopping/).
RECORD_KEYS = {"id", "text_digest", "scope", "capabilities", "level", "target_actor", "actor_confidence",
               "clause", "normalized", "condition", "referenced_fields", "compound_parent",
               "document_order", "source", "suite"}
SOURCE_KEYS = {"file", "start_line", "end_line", "section", "block_type", "page", "anchor"}

DOCS = {name: json.loads(path.read_text()) for name, path in FILES.items()}
RULES = {r["id"]: r for doc in DOCS.values() for r in doc["requirements"]}


def normalize(clause: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\*\*|`", "", clause)).strip().lower().rstrip(".")


def digest(context: str | None, normalized: str) -> str:
    """The extractor's text_digest: sha256 of context and wording joined by U+001F, first 10 hex."""
    return hashlib.sha256("\x1f".join((context or "", normalized)).encode()).hexdigest()[:10]


def markers(modules=None) -> dict[str, object]:
    """Every marked test function, by `module::name`."""
    names = modules or sorted(p.stem for p in Path(__file__).parent.glob("*test*.py"))
    found = {}
    for name in names:
        mod = importlib.import_module(name)
        for attr, fn in vars(mod).items():
            if attr.startswith("test") and callable(fn) and hasattr(fn, MARKER_ATTRIBUTE):
                found[f"{name}::{attr}"] = getattr(fn, MARKER_ATTRIBUTE)
    return found


def problems(catalog: dict, marked: dict) -> list[str]:
    """What is wrong between a catalog and the markers: unknown IDs, uncited rules."""
    out, cited = [], set()
    for test, m in marked.items():
        for rule_id in m.rule_ids:
            if rule_id not in catalog:
                out.append(f"{test} cites {rule_id}, which is not in the catalog")
            cited.add(rule_id)
    out += [f"{rule_id} has no test" for rule_id in sorted(set(catalog) - cited)]
    return out


MARKED = markers()


# --- the catalog's format ---------------------------------------------------------
@pytest.mark.parametrize("name", FILES)
def test_each_file_is_in_the_conformance_catalog_format(name):
    doc = DOCS[name]
    assert doc["schema_version"] == "1.0.0" and doc["suite"]["status"] == "PROPOSED"
    reqs = doc["requirements"]
    level = Counter(r["level"] for r in reqs)
    s = doc["summary"]
    assert s["total"] == len(reqs)
    assert {l: s[l.lower().replace(" ", "_") + "_count"] for l in LEVELS} == {l: level.get(l, 0) for l in LEVELS}
    assert s["by_level"] == dict(level)
    assert s["by_actor"] == dict(Counter(r["target_actor"] for r in reqs))
    assert s["by_file"] == dict(Counter(r["source"]["file"] for r in reqs))
    assert s["with_condition"] == sum(r["condition"] is not None for r in reqs)
    assert s["with_referenced_fields"] == sum(bool(r["referenced_fields"]) for r in reqs)
    for n, r in enumerate(reqs, 1):
        assert set(r) == RECORD_KEYS and set(r["source"]) == SOURCE_KEYS, r["id"]
        assert r["id"] == f"REQ-SERVICES-{name.upper()}-{n:04d}" and r["document_order"] == n
        assert r["level"] in LEVELS and f"**{r['level']}**" in r["clause"], r["id"]
        assert r["normalized"] == normalize(r["clause"]), (r["id"], normalize(r["clause"]))
        assert r["text_digest"] == digest(r["compound_parent"], r["normalized"]), (r["id"], digest(r["compound_parent"], r["normalized"]))
        assert r["suite"]["status"] == "PROPOSED" and r["capabilities"] == [], r["id"]
        for field in r["referenced_fields"]:
            assert f"`{field.split('.')[-1]}`" in r["clause"] or f"`{field}`" in r["clause"], (r["id"], field)


def test_ids_are_unique_and_well_formed():
    ids = [r["id"] for doc in DOCS.values() for r in doc["requirements"]]
    assert len(ids) == len(set(ids)) and all(ID_RE.match(i) for i in ids)


def test_each_rule_points_at_the_fixture_case_it_is_checked_against():
    for r in RULES.values():
        src = r["source"]
        lines = (ROOT / src["file"]).read_text().splitlines()
        first = lines[src["start_line"] - 1]
        want = f'"name": "{src["anchor"]}"' if src["anchor"] else '"_about"'
        assert want in first, (r["id"], first)
        assert src["start_line"] <= src["end_line"] <= len(lines)


# --- the catalog and the tests agree -----------------------------------------------
def test_every_rule_has_a_test_and_every_marker_names_a_rule():
    assert problems(RULES, MARKED) == []


def test_every_partial_citation_says_what_it_leaves_unchecked():
    for test, m in MARKED.items():
        for rule_id, gap in m.gaps:
            assert rule_id in m.rule_ids and gap.strip(), test


def test_the_check_catches_an_unknown_id_and_an_uncited_rule():
    """Negative control: the agreement check is not vacuous."""
    fake = {"x::test_fake": spec_assert("REQ-SERVICES-HOLD-9999")(lambda: None)._spec_marker}
    found = problems(RULES, {**MARKED, **fake})
    assert found == ["x::test_fake cites REQ-SERVICES-HOLD-9999, which is not in the catalog"]
    dropped = {t: m for t, m in MARKED.items() if "REQ-SERVICES-DEPOSIT-0008" not in m.rule_ids}
    assert problems(RULES, dropped) == ["REQ-SERVICES-DEPOSIT-0008 has no test"]
    with pytest.raises(ValueError):
        partly("REQ-SERVICES-HOLD-0001", " ")
