"""The public documents as files, and the passages that are made of them."""
import hashlib
import json
from pathlib import Path
from typing import List, Literal, NamedTuple, Optional

from pydantic import BaseModel, ConfigDict, Field

from service_chat.vector.snippets import split

PASSAGE_CHARACTERS = 900  # About 230 tokens, well inside the 512 that the embedding model reads
Collection = Literal["guideline", "coverage"]


class Section(BaseModel):
    heading: str = ""
    text: str


class Document(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
    collection: Collection
    source: str
    number: Optional[str] = None
    title: str
    url: str = Field(pattern=r"^https?://")
    published: Optional[str] = None
    version: str
    retrieved: str
    sections: List[Section]


class Passage(NamedTuple):
    id: str
    document_id: str
    section: int  # The section's place in the document, from 0
    position: int  # The passage's place in the document, from 0
    heading: str
    text: str
    embed_text: str  # With the title and heading, which say what a passage in the middle of a section is about
    content_hash: str


def load(folder: str) -> List[Document]:
    """Every document under the folder, in the order of their ids. Two with one id are a mistake."""
    found = {}
    for path in sorted(Path(folder).rglob("*.json")):
        document = Document.model_validate_json(path.read_text(encoding="utf-8"))
        if document.id in found:
            raise ValueError(f"Two documents have the id {document.id}")
        found[document.id] = document
    return [found[key] for key in sorted(found)]


def passages(document: Document) -> List[Passage]:
    found: List[Passage] = []
    for number, section in enumerate(document.sections):
        for text in split(section.text, PASSAGE_CHARACTERS):
            embed_text = f"{document.title} > {section.heading}\n{text}"
            found.append(Passage(f"{document.id}:{len(found)}", document.id, number, len(found), section.heading, text, embed_text,
                                 hashlib.sha256(embed_text.encode()).hexdigest()))
    return found


def revision(documents: List[Document]) -> str:
    """Changes when anything in any document does."""
    everything = [d.model_dump() for d in sorted(documents, key=lambda d: d.id)]
    return hashlib.sha256(json.dumps(everything, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
