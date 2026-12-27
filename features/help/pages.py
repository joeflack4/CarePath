"""
The user guide (docs/user-guide) as the pages that are sent to the help service. See docs/help-assistant.md.

The guide is written to be read on GitHub. Here its links between pages stay, its pictures are served by this app, its videos
and the links to other documents lead to GitHub, and the lines and tags that only make sense there are taken out.
"""
import hashlib
import html
import json
import posixpath
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "user-guide"
MEDIA = ROOT / "docs" / "media" / "user-guide"  # The image has its pictures, not its videos
GITHUB = "https://github.com/joeflack4/CarePath/blob/main/"
FIRST = "guide"  # README.md's slug, and the parent of the other pages
SECTION_URL = "/#help/{slug}/{anchor}"  # In the app (frontend_chat/src/services/navigate.js)
IMAGE_URL = "/api/help/media/{name}"

_NAVIGATION = re.compile(r"^\[User guide\]\(README\.md\).*\n\n?", re.MULTILINE)
_COLLAPSING = re.compile(r"^(?:</?details>|<summary>.*</summary>)\n\n?", re.MULTILINE)
_IMG = re.compile(r'<img src="([^"]+)" alt="([^"]*)"[^>]*>')
_LINK = re.compile(r"(!?)\[((?:[^\[\]]|\[[^\]]*\])*)\]\(([^)\s]+)\)")
_LISTED = re.compile(r"^\d+\. \[[^\]]+\]\(([\w-]+)\.md\)", re.MULTILINE)  # README.md's list of pages


def slug_of(name: str) -> str:
    return FIRST if name == "README" else name


def _rewritten(match: re.Match) -> str:
    image, words, target = match.groups()
    if re.match(r"[a-z]+:|#|/", target):
        return match[0]
    path, hash_, anchor = target.partition("#")
    found = posixpath.normpath(posixpath.join("docs/user-guide", path))
    folder, name = posixpath.split(found)
    if folder == "docs/user-guide" and name.endswith(".md"):
        return f"{image}[{words}]({slug_of(name[:-3])}.md{hash_}{anchor})"
    if folder == "docs/media/user-guide" and image:
        if name.endswith(".gif"):  # A video is too big for the image, so it's watched on GitHub
            return f"[Video: {words}]({GITHUB}{found})"
        return f"![{words}]({name})"
    return f"{image}[{words}]({GITHUB}{found}{hash_}{anchor})"


def prepared(markdown: str) -> str:
    """One page's Markdown, as the service gets it."""
    text = _COLLAPSING.sub("", _NAVIGATION.sub("", markdown))
    text = _IMG.sub(lambda img: f"![{html.unescape(img[2])}]({img[1]})", text)
    return _LINK.sub(_rewritten, text)


def read_pages(folder: Path = GUIDE) -> List[Dict[str, Any]]:
    """The pages in the order of README.md's list. A page that isn't listed there comes after them."""
    files = {path.stem: path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.md"))}
    listed = [name for name in _LISTED.findall(files.get("README", "")) if name in files]
    order = [name for name in ["README", *listed, *files] if name in files]
    pages = []
    for name in dict.fromkeys(order):  # Each once, in order
        slug = slug_of(name)
        title = re.search(r"^# (.+)$", files[name], re.MULTILINE)
        pages.append({"slug": slug, "title": title[1].strip() if title else slug, "url": f"/#help/{slug}",
                      "markdown": prepared(files[name]), "parent": None if slug == FIRST else FIRST, "position": len(pages)})
    return pages


def documents(folder: Path = GUIDE) -> Optional[Dict[str, Any]]:
    """What PUT /v1/help/docs takes, or None without the guide: sending nothing would remove every page."""
    pages = read_pages(folder)
    if not pages:
        return None
    body = {"section_url": SECTION_URL, "image_url": IMAGE_URL, "pages": pages}
    revision = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32]
    return {"revision": revision, **body}


def pictures(folder: Path = MEDIA) -> Dict[str, Path]:
    """The guide's pictures by name: the only files that /help/media serves."""
    return {path.name: path for path in folder.glob("*.png")}
