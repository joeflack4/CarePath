"""
Fetch the public documents that the guideline and policy search answers from, and write one JSON file for each to data/guidelines/.

    python scripts/fetch_guidelines.py                      # everything: about 10 minutes, mostly the pauses the sites ask for
    python scripts/fetch_guidelines.py --cache /tmp/pages   # keeps what it downloaded, to work on the parsing without asking the sites again
    python scripts/fetch_guidelines.py --only CMS           # one source

The wording is copied as it is: whole parts are left out, nothing is rewritten. What a page says is only ever copied, never acted on.
"""
import argparse
import datetime
import hashlib
import html
import json
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import httpx

OUT = Path(__file__).resolve().parent.parent / "data" / "guidelines"
AGENT = "CarePath-demo-fetch"
PAUSE = {"uspstf.ahrq.gov": 5.0, "www.cdc.gov": 1.5, "api.coverage.cms.gov": 0.5}   # seconds between requests; 5 is what robots.txt asks
LICENSED = re.compile(r"\bCPT\b.{0,200}?\b\d{4}[0-9FTU]\b|\b\d{4}[0-9FTU]\b.{0,200}?\bCPT\b", re.DOTALL)

# Medicare's National Coverage Determinations, by their number in the NCD Manual
NCDS = """
240.4 240.4.1 240.2 240.2.1 240.8 240.9 40.1 40.2 280.14 180.1
100.1 40.5 210.12 210.11 20.10.1 20.31 20.31.1 20.31.2 20.31.3 20.35
20.4 20.32 20.33 20.38 20.37 20.34 20.40 20.36 20.39 20.8.3 20.8.4 20.9.1 20.7 20.19 20.29
110.24 110.23 110.22 90.2 200.3
220.1 220.2 220.4 220.6.1 220.6.13 220.6.17
210.1 210.2 210.2.1 210.3 210.4.1 210.6 210.7 210.8 210.9 210.10 210.13 210.14 210.15
30.3 30.3.3 280.1 280.3 280.4 280.7 280.8 280.16 280.6
50.1 50.3 160.18 160.24 160.27 150.3 230.18 270.3 170.3
140.2 140.9 260.1 260.3 260.9
""".split()

# US Preventive Services Task Force: the page of each topic
TOPICS = """
colorectal-cancer-screening breast-cancer-screening cervical-cancer-screening lung-cancer-screening prostate-cancer-screening
skin-cancer-screening abdominal-aortic-aneurysm-screening brca-related-cancer-risk-assessment-genetic-counseling-and-genetic-testing
hypertension-in-adults-screening statin-use-in-adults-preventive-medication aspirin-to-prevent-cardiovascular-disease-preventive-medication
atrial-fibrillation-screening screening-for-prediabetes-and-type-2-diabetes obesity-in-adults-interventions
obesity-in-children-and-adolescents-screening tobacco-use-in-adults-and-pregnant-women-counseling-and-interventions
tobacco-and-nicotine-use-prevention-in-children-and-adolescents-primary-care-interventions
unhealthy-alcohol-use-in-adolescents-and-adults-screening-and-behavioral-counseling-interventions screening-depression-suicide-risk-adults
screening-depression-suicide-risk-children-adolescents anxiety-adults-screening screening-anxiety-children-adolescents
perinatal-depression-preventive-interventions intimate-partner-violence-and-abuse-of-elderly-and-vulnerable-adults-screening
osteoporosis-screening falls-prevention-community-dwelling-older-adults-interventions cognitive-impairment-in-older-adults-screening
obstructive-sleep-apnea-in-adults-screening human-immunodeficiency-virus-hiv-infection-screening
prevention-of-human-immunodeficiency-virus-hiv-infection-pre-exposure-prophylaxis hepatitis-c-screening
hepatitis-b-virus-infection-screening latent-tuberculosis-infection-screening chlamydia-and-gonorrhea-screening
syphilis-infection-nonpregnant-adults-adolescents-screening sexually-transmitted-infections-behavioral-counseling
folic-acid-for-the-prevention-of-neural-tube-defects-preventive-medication
low-dose-aspirin-use-for-the-prevention-of-morbidity-and-mortality-from-preeclampsia-preventive-medication gestational-diabetes-screening
hypertensive-disorders-pregnancy-screening breastfeeding-primary-care-interventions
prevention-of-dental-caries-in-children-younger-than-age-5-years-screening-and-interventions1 lipid-disorders-in-children-screening
menopausal-hormone-therapy-preventive-medication
""".split()


def mmwr(title_id, path, *keep):
    """A CDC report in MMWR. `keep` are the headings whose text is taken, with everything under them."""
    return {"id": title_id, "path": path, "keep": keep}


CDC = [
    mmwr("cdc-opioids-2022", "mmwr/volumes/71/rr/rr7103a1.htm", "Summary", "Recommendations"),
    mmwr("cdc-hepatitis-b-testing-2023", "mmwr/volumes/72/rr/rr7201a1.htm", "Summary", "Interpretation of Screening Tests",
         "HBV Screening and Testing Recommendations"),
    mmwr("cdc-hepatitis-c-screening-2020", "mmwr/volumes/69/rr/rr6902a1.htm", "Summary", "Recommendations"),
    mmwr("cdc-doxy-pep-2024", "mmwr/volumes/73/rr/rr7302a1.htm", "Summary", "Potential Harms from Doxycycline", "Recommendations"),
    {"id": "cdc-sti-chlamydia", "path": "std/treatment-guidelines/chlamydia.htm"},
    {"id": "cdc-sti-gonorrhea", "path": "std/treatment-guidelines/gonorrhea-adults.htm"},
    {"id": "cdc-sti-syphilis", "path": "std/treatment-guidelines/p-and-s-syphilis.htm"},
    {"id": "cdc-adult-immunization-notes", "path": "vaccines/hcp/imz-schedules/adult-notes.html"},
    {"id": "cdc-tb-blood-test", "path": "tb/hcp/testing-diagnosis/interferon-gamma-release-assay.html"},
    {"id": "cdc-tb-skin-test", "path": "tb/hcp/testing-diagnosis/tuberculin-skin-test.html"},
    {"id": "cdc-diabetes-testing", "path": "diabetes/diabetes-testing/index.html"},
    {"id": "cdc-blood-pressure-measuring", "path": "high-blood-pressure/measure/index.html"},
]
# Lines of a page that are for moving around in it, and the date at its foot
FURNITURE = re.compile(r"^(top|top of page|next|previous|print|(jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)\.? \d{1,2}, \d{4})$", re.IGNORECASE)
# Headings that are never part of the text
DROP = re.compile(r"^(on this page|references|resources|related (pages|resources)|.*training materials|additional tools and resources"
                  r"|other related uspstf recommendations|acknowledg|.*conflicts? of interest|content source|sources?)\b", re.IGNORECASE)


# --- Downloading

class Web:
    def __init__(self, cache: Path | None):
        self.cache, self.last = cache, {}
        self.client = httpx.Client(headers={"User-Agent": AGENT}, follow_redirects=True, timeout=60)

    def get(self, url: str) -> str:
        saved = self.cache / hashlib.sha1(url.encode()).hexdigest() if self.cache else None
        if saved and saved.exists():
            return saved.read_text()
        host = urlsplit(url).netloc
        for attempt in range(3):
            time.sleep(max(0.0, self.last.get(host, 0) + PAUSE.get(host, 2.0) * (attempt + 1) - time.monotonic()))
            try:
                answer = self.client.get(url)
                self.last[host] = time.monotonic()
                answer.raise_for_status()
                break
            except httpx.HTTPError:
                self.last[host] = time.monotonic()
                if attempt == 2:
                    raise
        if saved:
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_text(answer.text)
        return answer.text


# --- HTML to plain text

VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr", "area", "base", "col", "embed", "param", "track"}
SKIP = {"script", "style", "nav", "button", "noscript", "svg", "form", "iframe", "figure", "img", "select"}
BLOCK = {"address", "article", "aside", "blockquote", "body", "caption", "dd", "div", "dl", "dt", "figcaption", "footer", "header", "main", "ol", "p",
         "pre", "section", "table", "tbody", "tfoot", "thead", "tr", "ul", "li", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"}
CLOSES = {"li": {"li"}, "p": {"p"}, "tr": {"tr"}, "td": {"td", "th"}, "th": {"td", "th"}}
# A new one of these may not close an open one outside these: a list inside a list item keeps the outer item open
FENCE = {"li": {"ul", "ol"}, "tr": {"table"}, "td": {"table", "tr"}, "th": {"table", "tr"}, "p": BLOCK - {"p"}}
HIDDEN_CLASS = re.compile(r"\b(returnTOC|d-none|sr-only|visually-hidden|noindex|page-content-sources|page-share-syndication|no-syndicate"
                          r"|cdc-toc|dfe-toc|toc-wrapper|tp-link-policy)\b")


class Node:
    def __init__(self, tag, attrs=None, parent=None):
        self.tag, self.attrs, self.parent, self.kids = tag, attrs or {}, parent, []

    def walk(self):
        yield self
        for kid in self.kids:
            if isinstance(kid, Node):
                yield from kid.walk()

    def find(self, test):
        return next((node for node in self.walk() if test(node)), None)

    def raw(self) -> str:
        return "".join(kid if isinstance(kid, str) else kid.raw() for kid in self.kids)


class Tree(HTMLParser):
    def __init__(self, text: str):
        super().__init__(convert_charrefs=True)
        self.root = self.here = Node("#root")
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in CLOSES:
            node = self.here
            while node.parent and node.tag not in FENCE[tag]:
                if node.tag in CLOSES[tag]:
                    self.here = node.parent
                    break
                node = node.parent
        node = Node(tag, {key: value or "" for key, value in attrs}, self.here)
        self.here.kids.append(node)
        if tag not in VOID:
            self.here = node

    def handle_endtag(self, tag):
        node = self.here
        while node.parent:
            if node.tag == tag:
                self.here = node.parent
                return
            node = node.parent

    def handle_data(self, data):
        self.here.kids.append(data)


def clean(text: str) -> str:
    text = re.sub(r"[\u200b\ufeff\u00ad]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def skipped(node: Node) -> bool:
    in_heading = node.tag == "button" and node.parent and re.fullmatch(r"h[1-6]", node.parent.tag)   # the headings of parts that fold
    if (node.tag in SKIP and not in_heading) or HIDDEN_CLASS.search(node.attrs.get("class", "")) or "display:none" in node.attrs.get("style", "").replace(" ", ""):
        return True
    if node.tag == "sup":   # reference marks: they point to the references, which are left out
        links = [inner.attrs.get("href", "") for inner in node.walk() if inner.tag == "a"]
        return bool(links) and all(link.startswith("#") or "#" in link for link in links)
    return False


def blocks(node: Node) -> list:
    """The text under a node, as (kind, level, text): kind is "h", "p", "li", "row" or "strong" (a paragraph that is all bold)."""
    found, line = [], []

    def flush(kind="p", level=0):
        text = clean("".join(line))
        line.clear()
        if text and not FURNITURE.match(text):
            found.append((kind, level, text))

    def walk(node, kind):
        for kid in node.kids:
            if isinstance(kid, str):
                line.append(kid.replace("\n", " "))
            elif skipped(kid):
                continue
            elif kid.tag == "br":
                flush(kind)
            elif re.fullmatch(r"h[1-6]", kid.tag):
                flush(kind)
                name = " ".join(text for _, _, text in blocks(kid))
                if name:
                    found.append(("h", int(kid.tag[1]), name))
            elif kid.tag == "tr":
                flush(kind)
                cells = []
                for cell in (c for c in kid.kids if isinstance(c, Node) and c.tag in ("td", "th")):
                    text = " ".join(("- " if k == "li" else "") + t for k, _, t in blocks(cell))
                    if text:
                        cells.append(text)
                if cells:
                    found.append(("row", 0, " | ".join(cells)))
            elif kid.tag == "li":
                flush(kind)
                first = len(found)
                walk(kid, "li")
                flush("li")
                # only the first block of an item carries its mark
                found[first + 1:] = [("p", 0, t) if k == "li" and not _is_item(kid, t) else (k, v, t) for k, v, t in found[first + 1:]]
            elif kid.tag == "p":
                flush(kind)
                walk(kid, kind)
                flush("strong" if kind == "p" and all_bold(kid) else kind)
            elif kid.tag in BLOCK:
                flush(kind)
                walk(kid, kind)
                flush(kind)
            else:
                walk(kid, kind)

    walk(node, "p")
    flush()
    return found


def _is_item(item: Node, text: str) -> bool:
    """Whether this text is the start of a list item inside `item`."""
    return any(clean(inner.raw()).startswith(text[:40]) for inner in item.walk() if inner.tag == "li" and inner is not item)


def all_bold(node: Node) -> bool:
    def plain(node):
        for kid in node.kids:
            if isinstance(kid, str):
                yield kid
            elif kid.tag not in ("strong", "b", "u") and not skipped(kid):
                yield from plain(kid)
    return not clean("".join(plain(node))) and bool(clean(node.raw()))


def join(found: list) -> str:
    """Paragraphs apart by an empty line, the items of a list and the rows of a table on lines of their own."""
    text, before = "", None
    for kind, _, part in found:
        part = f"- {part}" if kind == "li" else part
        if before:
            text += "\n" if kind == before and kind in ("li", "row") else "\n\n"
        text, before = text + part, kind
    return text


class Sections:
    def __init__(self):
        self.list = []

    def add(self, heading: str, found: list):
        text = join(found)
        if text:
            self.list.append({"heading": clean(heading), "text": text})


def by_headings(found: list, sections: Sections, start: str, keep=None, grouped=False):
    """A new section at each heading, named by the headings above it. With `keep`, only the text under those headings."""
    path, part = [], []   # path: (level, heading)

    def close():
        names = [name for _, name in path]
        wanted = not keep or any(name in keep for name in names)
        if part and wanted and not any(DROP.match(name) for name in names):
            sections.add(": ".join(names[-3:]) or start, part)
        part.clear()

    for kind, level, text in found:
        if kind == "h" and level > 1:
            close()
            if grouped:   # the immunization notes: the vaccine is an h3, and its parts are h2
                level = {3: 2, 2: 3}.get(level, level)
            path[:] = [(n, name) for n, name in path if n < level] + [(level, text)]
        elif kind != "h":
            part.append((kind, level, text))
    close()


# --- CMS

CMS = "https://api.coverage.cms.gov/v1"
CMS_FIELDS = [("benefit_category", "Benefit Category"), ("item_service_description", "Item/Service Description"),
              ("indications_limitations", "Indications and Limitations of Coverage"), ("cross_reference", "Cross Reference"),
              ("other_text", "Other")]
# A bold line such as "B. Nationally Covered Indications" or "2. Nationally Non-Covered Indications" starts a part of a field
PART = re.compile(r"^([A-Z]|\d{1,2}|[IVX]{1,4})\s?[.)]\s|^(Nationally|General|Other)\b")


def iso(date: str, form: str) -> str | None:
    try:
        return datetime.datetime.strptime(clean(date), form).date().isoformat()
    except ValueError:
        return None


def cms(web: Web):
    listed = json.loads(web.get(f"{CMS}/reports/national-coverage-ncd/"))["data"]
    by_number = {row["document_display_id"]: row for row in listed
                 if "RETIRED" not in row["title"].upper() and "REPLACED" not in row["title"].upper()}
    for number in NCDS:
        if number not in by_number:
            print(f"  leaving out NCD {number}: not listed, or retired", file=sys.stderr)
            continue
        row = by_number[number]
        ncd, version = row["document_id"], row["document_version"]
        data = json.loads(web.get(f"{CMS}/data/ncd?ncdid={ncd}&ncdver={version}"))["data"][0]
        if clean(data.get("ama_statement") or ""):
            print(f"  leaving out NCD {number}: it has an AMA statement", file=sys.stderr)
            continue
        sections = Sections()
        for field, name in CMS_FIELDS:
            found = blocks(Tree(html.unescape(str(data.get(field) or ""))).root)
            heading, part = name, []
            for block in found:
                if block[0] in ("strong", "h") and len(block[2]) < 120 and PART.match(block[2]):
                    sections.add(heading, part)
                    heading, part = f"{name}: {block[2]}", []
                else:
                    part.append(block)
            sections.add(heading, part)
        sections.list = [s for s in sections.list if not re.search(r"\bCPT\b", s["text"]) and s["text"] not in ("N/A", "None")]
        yield {"id": f"ncd-{number}", "collection": "coverage", "source": "CMS", "number": number, "title": clean(html.unescape(data["title"])),
               "url": f"https://www.cms.gov/medicare-coverage-database/view/ncd.aspx?ncdid={ncd}&ncdver={version}",
               "published": iso(data.get("effective_date") or "", "%m/%d/%Y"), "version": f"Version {version}", "sections": sections.list}


# --- USPSTF

USPSTF = "https://uspstf.ahrq.gov/uspstf/recommendation/"
TAKE = ("Importance", "Rationale", "USPSTF Assessment of Magnitude of Net Benefit", "Practice Considerations", "Clinical Considerations")


def uspstf(web: Web):
    for topic in TOPICS:
        url = USPSTF + topic
        page = web.get(url)
        root = Tree(page).root
        title = root.find(lambda n: n.tag == "h1" and n.attrs.get("data-qa") == "extendedtitle")
        date = root.find(lambda n: n.attrs.get("data-qa") == "pubdate")
        if not title or not date:
            print(f"  leaving out {topic}: the page has no title or date", file=sys.stderr)
            continue
        if re.search(r"(this (topic|recommendation)[^.<]{0,60}(is )?(inactive|archived|out of date))", page, re.IGNORECASE):
            print(f"  leaving out {topic}: the page says it is inactive or archived", file=sys.stderr)
            continue
        published = iso(clean(date.raw()), "%B %d, %Y")
        sections = Sections()

        summary = root.find(lambda n: "field--name-field-recommendation-summary" in n.attrs.get("class", ""))
        if summary:
            sections.add("Recommendation Summary", blocks(summary))
        # The clinician summary stands in the block after its own heading
        heading = root.find(lambda n: n.tag == "h3" and clean(n.raw()) in ("Clinician Summary", "Clinical Summary"))
        if heading:
            box = heading.parent if "title-with-btn" in heading.parent.attrs.get("class", "") else heading
            after = [k for k in box.parent.kids[box.parent.kids.index(box) + 1:] if isinstance(k, Node)]
            if after and "collapse" in after[0].attrs.get("class", ""):
                sections.add("Clinician Summary", blocks(after[0]))
        for card in (n for n in root.walk() if "card" in n.attrs.get("class", "").split()):
            name = card.find(lambda n: "card-title" in n.attrs.get("class", "").split())
            body = card.find(lambda n: "card-body" in n.attrs.get("class", "").split())
            name = clean(name.raw()) if name else ""
            if body and name in TAKE:
                found = blocks(body)
                by_headings([("h", 2, name)] + [(k, max(v, 3) if k == "h" else v, t) for k, v, t in found], sections, name)
        if not any(s["heading"].startswith(("Practice Considerations", "Clinical Considerations")) for s in sections.list):
            print(f"  note: {topic} has no Practice Considerations", file=sys.stderr)
        if re.search(r"(reprinted|reproduced|adapted) with permission|©", json.dumps(sections.list, ensure_ascii=False), re.IGNORECASE):
            sections.list = [s for s in sections.list
                             if not re.search(r"(reprinted|reproduced|adapted) with permission|©", s["text"], re.IGNORECASE)]
            print(f"  note: {topic}: left out a section that says it is someone else's", file=sys.stderr)
        yield {"id": f"uspstf-{topic.removesuffix('1')}", "collection": "guideline", "source": "USPSTF", "number": None,
               "title": clean(title.raw()), "url": url, "published": published, "version": published[:4] if published else "",
               "sections": sections.list}


# --- CDC

def cdc(web: Web):
    for doc in CDC:
        url = f"https://www.cdc.gov/{doc['path']}"
        page = web.get(url)
        root = Tree(page).root
        meta = {n.attrs.get("property"): n.attrs.get("content", "") for n in root.walk() if n.tag == "meta" and "property" in n.attrs}
        main = root.find(lambda n: n.tag == "main")
        title = clean(main.find(lambda n: n.tag == "h1").raw())
        dateline = main.find(lambda n: "dateline" in n.attrs.get("class", "").split())
        dated = re.search(r"/\s*([A-Z][a-z]+ \d{1,2}, \d{4})\s*/", clean(dateline.raw())) if dateline else None
        published = iso(dated[1] if dated else meta.get("cdc:first_published", ""), "%B %d, %Y")
        reviewed = meta.get("cdc:last_reviewed", "")[:40]
        version = published[:4] if dated else f"Reviewed {re.sub(r',? [0-9:]+ [AP]M$', '', reviewed)}" if reviewed else (published or "")[:4]
        sections = Sections()
        body = main.find(lambda n: "content-fullwidth" in n.attrs.get("class", "").split()) if dated else None
        body = body or main.find(lambda n: "cdc-page-content" in n.attrs.get("class", "").split()) or main
        if dated is None:
            body = main.find(lambda n: "content" in n.attrs.get("class", "").split() and "col" in n.attrs.get("class", "").split()) or body
        found = blocks(body)
        if doc.get("keep"):   # of each of the report's recommendations, the reasons are left out
            kept, rationale = [], 0
            for block in found:
                kind, level, text = block
                if rationale and kind == "h" and level <= rationale:
                    rationale = 0
                if kind == "h" and text == "Supporting Rationale":
                    rationale = level
                if not rationale:
                    kept.append(block)
            found = kept
        by_headings(found, sections, "Overview", keep=doc.get("keep"), grouped="immunization" in doc["id"])
        yield {"id": doc["id"], "collection": "guideline", "source": "CDC", "number": None, "title": title, "url": url,
               "published": published, "version": version, "sections": sections.list}


# --- Writing

README = """# Public documents for the guideline and policy search

One JSON file for each document, written by [`scripts/fetch_guidelines.py`](../../scripts/fetch_guidelines.py). Don't edit them by hand.

**This is a demo, not medical advice.** It is not endorsed by AHRQ, HHS, CDC or CMS. The text is reproduced unchanged, but only in part:
whole parts are left out, and so are reference marks, pictures and the layout of tables. For the current version, open the source
(the `url` of each file). It is not for sale.

| Folder | What | Terms |
|---|---|---|
| `uspstf/` | Recommendations of the US Preventive Services Task Force: the summary, the clinician summary, importance, net benefit and practice (or clinical) considerations | [Copyright notice](https://uspstf.ahrq.gov/uspstf/recommendation-topics/copyright-notice): AHRQ allows reproduction without changes, not for a fee; cite the USPSTF page |
| `cdc/` | Some CDC guidelines and pages for clinicians: parts of four MMWR reports and eight web pages | [Use of agency materials](https://www.cdc.gov/other/agencymaterials.html): most are in the public domain; naming CDC is not an endorsement |
| `cms/` | Medicare's National Coverage Determinations, from the [Medicare Coverage Database API](https://api.coverage.cms.gov/) | Work of the US government. Left out: the laboratory code lists, anything with an AMA/CPT statement or codes, and all local coverage documents |

USPSTF work is from the U.S. Preventive Services Task Force. Its recommendations are independent of the U.S. government.

## Refreshing

    python scripts/fetch_guidelines.py
    python -m pytest tests/test_guideline_documents.py

A file whose text is unchanged keeps its `retrieved` date. After a refresh, check the quotes in
[`evals/data/guideline-questions.json`](../../evals/data/guideline-questions.json), which the test does, and load the database again with
`scripts/load_guidelines.py`.
"""


def write(document: dict) -> Path:
    path = OUT / document["source"].lower() / f"{document['id']}.json"
    whole = json.dumps(document, ensure_ascii=False)
    if LICENSED.search(whole):
        raise ValueError(f"{document['id']} mentions CPT with a code: not written")
    if not document["sections"]:
        raise ValueError(f"{document['id']} has no text: has the page changed?")
    keys = ["id", "collection", "source", "number", "title", "url", "published", "version"]
    old = json.loads(path.read_text()) if path.exists() else None
    same = old and all(old[key] == document[key] for key in [*keys, "sections"])
    retrieved = old["retrieved"] if same else datetime.date.today().isoformat()
    ordered = {**{key: document[key] for key in keys}, "retrieved": retrieved, "sections": document["sections"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ordered, ensure_ascii=False, indent=1) + "\n")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cache", type=Path, help="keep downloaded pages in this folder, and read them from it next time")
    parser.add_argument("--only", choices=["CMS", "USPSTF", "CDC"])
    args = parser.parse_args()
    web = Web(args.cache)
    sources = {"CMS": cms, "USPSTF": uspstf, "CDC": cdc}
    for source, fetch in sources.items():
        if args.only not in (None, source):
            continue
        print(source)
        written = {write(document) for document in fetch(web)}
        for stale in set((OUT / source.lower()).glob("*.json")) - written:
            print(f"  removing {stale.name}: no longer fetched")
            stale.unlink()
        print(f"  {len(written)} documents, {sum(path.stat().st_size for path in written) / 1e6:.2f} MB")
    (OUT / "README.md").write_text(README)


if __name__ == "__main__":
    main()
