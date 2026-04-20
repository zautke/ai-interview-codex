"""Document loaders: PDF / Markdown / HTML / plain text → RawDocument."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class RawDocument:
    text: str
    metadata: dict = field(default_factory=dict)

    @property
    def doc_id(self) -> str:
        return self.metadata.setdefault("doc_id", str(uuid.uuid4()))


def _stamp_metadata(path: Path) -> dict:
    return {
        "doc_id": str(uuid.uuid5(uuid.NAMESPACE_URL, str(path.resolve()))),
        "source": str(path),
        "title": path.stem,
        "doc_type": path.suffix.lstrip(".").lower() or "text",
        "ingested_at": datetime.now(timezone.utc).isoformat(),
    }


def load_text(path: Path) -> RawDocument:
    return RawDocument(text=path.read_text(encoding="utf-8", errors="replace"), metadata=_stamp_metadata(path))


def load_markdown(path: Path) -> RawDocument:
    # Keep markdown as-is; chunker handles structure.
    return load_text(path)


def load_html(path: Path) -> RawDocument:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="replace"), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    meta = _stamp_metadata(path)
    if soup.title and soup.title.string:
        meta["title"] = soup.title.string.strip()
    return RawDocument(text=text, metadata=meta)


def load_pdf(path: Path) -> RawDocument:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [p.extract_text() or "" for p in reader.pages]
    meta = _stamp_metadata(path)
    meta["page_count"] = len(pages)
    return RawDocument(text="\n\n".join(pages), metadata=meta)


_LOADERS = {
    ".md": load_markdown,
    ".markdown": load_markdown,
    ".txt": load_text,
    ".html": load_html,
    ".htm": load_html,
    ".pdf": load_pdf,
}


def load_path(path: Path) -> RawDocument:
    """Load a single file by extension."""
    loader = _LOADERS.get(path.suffix.lower())
    if loader is None:
        raise ValueError(f"No loader registered for {path.suffix}")
    return loader(path)


def load_corpus(roots: list[Path], extensions: tuple[str, ...] = (".md", ".txt", ".html", ".pdf")) -> list[RawDocument]:
    """Walk multiple roots and load every supported file."""
    docs: list[RawDocument] = []
    for root in roots:
        if root.is_file():
            if root.suffix.lower() in extensions:
                docs.append(load_path(root))
            continue
        for ext in extensions:
            for path in root.rglob(f"*{ext}"):
                if any(part.startswith(".") for part in path.parts):
                    continue  # skip hidden
                docs.append(load_path(path))
    return docs
