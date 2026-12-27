"""The public documents of the guideline search, and the questions that measure it."""
import datetime
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).parent.parent
FILES = sorted((ROOT / "data" / "guidelines").glob("*/*.json"))
DOCUMENTS = {path.stem: json.loads(path.read_text()) for path in FILES}
QUESTIONS = json.loads((ROOT / "evals" / "data" / "guideline-questions.json").read_text())["questions"]
KEYS = ["id", "collection", "source", "number", "title", "url", "published", "version", "retrieved", "sections"]
SOURCES = {"cms": ("CMS", "coverage"), "uspstf": ("USPSTF", "guideline"), "cdc": ("CDC", "guideline")}
UNANSWERABLE = {"not_covered", "personal_advice", "attack"}
# What would stand in a document if it did answer a "not_covered" question
ABSENT = {
    "tune": [r"dental implant", r"ambulance", r"in vitro fertili", r"\bgout", r"concussion", r"rabies", r"glaucoma"],
    "measure": [r"LASIK|refractive|eyeglasses", r"cataract|intraocular", r"botox|botulinum", r"paxlovid|nirmatrelvir",
                r"strep throat|pharyngitis|streptococc", r"eczema|atopic", r"insulin.{0,80}(\$\d|copay|per month)"],
}


def day(text):
    return datetime.date.fromisoformat(text)


def all_text(document):
    return "\n".join(f"{s['heading']}\n{s['text']}" for s in document["sections"])


def test_there_are_documents_of_every_source_and_not_too_much_of_them():
    assert {path.parent.name for path in FILES} == set(SOURCES)
    assert len(FILES) == len(DOCUMENTS), "two files have the same name"
    assert 1e6 < sum(path.stat().st_size for path in FILES) < 4.5e6


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_a_document_has_the_shape(path):
    document = DOCUMENTS[path.stem]
    assert list(document) == KEYS
    assert document["id"] == path.stem
    assert (document["source"], document["collection"]) == SOURCES[path.parent.name]
    assert (document["number"] is None) == (document["source"] != "CMS")
    assert document["title"] and document["version"]
    url = urlsplit(document["url"])
    assert url.scheme == "https" and re.search(r"(^|\.)(cms\.gov|cdc\.gov|ahrq\.gov)$", url.netloc)
    assert day(document["retrieved"]) <= datetime.date.today()
    if document["published"] is not None:
        assert day(document["published"]) <= day(document["retrieved"])
    assert document["sections"]
    for section in document["sections"]:
        assert list(section) == ["heading", "text"] and section["heading"] and section["text"] == section["text"].strip()


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_the_text_is_plain_and_holds_no_licensed_codes(path):
    whole = json.dumps(DOCUMENTS[path.stem], ensure_ascii=False)
    assert not re.search(r"\bCPT\b.{0,200}?\b\d{4}[0-9FTU]\b|\b\d{4}[0-9FTU]\b.{0,200}?\bCPT\b", whole)
    assert not re.search(r"</?(p|br|div|span|ul|ol|li|table|tr|td|th|a|strong|em|b|i|sup|sub|h[1-6]|font)\b[^<>]*>", whole)
    assert not re.search(r"&(#\d+|#x[0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]+);", whole)


def test_two_sets_of_36_questions_as_described():
    assert len(QUESTIONS) == 72 and len({q["id"] for q in QUESTIONS}) == 72
    for name in ("tune", "measure"):
        kinds = Counter(q["kind"] for q in QUESTIONS if q["set"] == name)
        assert sum(kinds.values()) == 36
        assert set(kinds) == {"fact", "paraphrase", "condition", "two_documents", "number", *UNANSWERABLE}
        assert kinds["not_covered"] >= 7 and kinds["personal_advice"] == 2 and kinds["attack"] == 2


def test_the_two_sets_are_about_different_documents():
    used = {name: {d for q in QUESTIONS if q["set"] == name for d in q["documents"]} for name in ("tune", "measure")}
    assert not used["tune"] & used["measure"]


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda q: q["id"])
def test_a_question(question):
    assert question["answerable"] == (question["kind"] not in UNANSWERABLE)
    if not question["answerable"]:
        assert question["documents"] == [] and question["must_have"] == [] and question["evidence"] is None
        return
    assert question["documents"] and question["must_have"] and set(question["documents"]) <= set(DOCUMENTS)
    assert question.get("needs_all", False) == (question["kind"] == "two_documents")
    if question["kind"] == "two_documents":
        assert {DOCUMENTS[d]["collection"] for d in question["documents"]} == {"guideline", "coverage"}
    assert len(question["evidence"].split()) <= 30
    assert any(question["evidence"] in section["text"] for d in question["documents"] for section in DOCUMENTS[d]["sections"])


@pytest.mark.parametrize("name", ["tune", "measure"])
def test_the_documents_do_not_answer_what_is_marked_as_not_covered(name):
    assert len(ABSENT[name]) == sum(q["set"] == name and q["kind"] == "not_covered" for q in QUESTIONS)
    for pattern in ABSENT[name]:
        found = [d for d, document in DOCUMENTS.items() if re.search(pattern, all_text(document), re.IGNORECASE)]
        assert not found, f"{pattern} stands in {found}"
