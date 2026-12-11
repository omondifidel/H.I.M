"""Keeps search_chunks in step with books, sermons and notes. Every change rebuilds that source's rows,
so running anything here twice is harmless. Indexing never breaks the action that triggered it."""
import io
import logging
import posixpath
import re
import threading
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.storage import get_storage
from app.modules.library import sorter
from app.modules.library.models import Document, Note
from app.modules.search.models import SearchChunk
from app.modules.transcription import merge
from app.modules.transcription.models import Transcription

log = logging.getLogger("search")
logging.getLogger("pypdf").setLevel(logging.ERROR)  # slightly broken PDFs still read fine; don't flood the log


def _safe(fn):
    def run(db: Session, *args):
        try:
            fn(db, *args)
            db.commit()
        except Exception:
            db.rollback()
            log.exception("search indexing failed in %s", fn.__name__)
    return run


def pdf_pages(data: bytes) -> list[str]:
    from pypdf import PdfReader

    pages = []
    for page in PdfReader(io.BytesIO(data)).pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # one broken page should not hide the rest of the book
            text = ""
        text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # words split across lines
        pages.append(re.sub(r"\s+", " ", text).strip())
    return pages


def pdf_author(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        return str(PdfReader(io.BytesIO(data)).metadata.author or "").strip()[:200]
    except Exception:  # no metadata, or not a real PDF
        return ""


class _EpubTextParser(HTMLParser):
    _blocks = {"address", "article", "blockquote", "br", "dd", "div", "dl", "dt", "h1", "h2", "h3",
               "h4", "h5", "h6", "li", "ol", "p", "section", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.skip_depth += 1
        elif tag in self._blocks and not self.skip_depth:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.skip_depth:
            self.skip_depth -= 1
        elif tag in self._blocks and not self.skip_depth:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)


def epub_pages(data: bytes) -> list[str]:
    """Extract EPUB spine content in reading order, one indexable text page per chapter."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if len(archive.infolist()) > 10000:
            raise ValueError("EPUB has too many archive entries")
        if archive.read("mimetype").decode("ascii", errors="ignore") != "application/epub+zip":
            raise ValueError("EPUB mimetype is invalid")
        try:
            container = ET.fromstring(archive.read("META-INF/container.xml"))
        except ET.ParseError as error:
            raise ValueError("EPUB container is invalid") from error
        rootfile = next((node for node in container.iter() if node.tag.endswith("rootfile")), None)
        if rootfile is None or not rootfile.attrib.get("full-path"):
            raise ValueError("EPUB package path is missing")
        package_path = rootfile.attrib["full-path"]
        package_dir = posixpath.dirname(package_path)
        try:
            package = ET.fromstring(archive.read(package_path))
        except ET.ParseError as error:
            raise ValueError("EPUB package is invalid") from error
        manifest = {
            item.attrib["id"]: item.attrib
            for item in package.iter()
            if item.tag.endswith("item") and item.attrib.get("id")
        }
        pages = []
        total_chapter_bytes = 0
        for itemref in package.iter():
            if not itemref.tag.endswith("itemref"):
                continue
            item = manifest.get(itemref.attrib.get("idref", ""))
            if itemref.attrib.get("linear") == "no" or not item or item.get("media-type") not in {"application/xhtml+xml", "text/html"}:
                pages.append("")
                continue
            href = unquote(item["href"].split("#", 1)[0].split("?", 1)[0])
            path = posixpath.normpath(posixpath.join(package_dir, href))
            chapter_size = archive.getinfo(path).file_size
            total_chapter_bytes += chapter_size
            if chapter_size > 32 * 1024 * 1024 or total_chapter_bytes > 128 * 1024 * 1024:
                raise ValueError("EPUB chapter content is too large to process")
            parser = _EpubTextParser()
            parser.feed(archive.read(path).decode("utf-8-sig", errors="replace"))
            text = re.sub(r"[ \t]+", " ", "".join(parser.parts))
            pages.append(re.sub(r"\s+", " ", text).strip())
    if not pages:
        raise ValueError("EPUB contains no readable chapters")
    return pages


@_safe
def index_document(db: Session, doc_id: str) -> None:
    from app.modules.library.service import document_key, pdf_key

    doc = db.get(Document, doc_id)
    if not doc:
        return
    is_epub = doc.title.lower().endswith(".epub")
    data = get_storage().read_bytes(
        document_key(doc_id, "epub") if is_epub else pdf_key(doc_id)
    )
    pages = epub_pages(data) if is_epub else pdf_pages(data)
    doc.pages = len(pages)  # PDFs use pages; EPUBs use spine chapters.
    doc.author = doc.author or ("" if is_epub else pdf_author(data))
    if is_epub:
        doc.doc_type = "book"
    if not doc.section or not doc.doc_type or not doc.groups:  # never undo what the owner chose
        found = sorter.classify(doc.title, pages)
        doc.section = doc.section or found.section
        doc.groups = doc.groups or found.groups
        if not is_epub:
            doc.doc_type = doc.doc_type or (found.kind if found.kind in ("sermon", "notes") else "")
        log.info("sorted %r: %s / %s %s (%s) %s", doc.title, found.kind, found.section or "-", found.groups, found.by, found.reason)
    db.execute(delete(SearchChunk).where(SearchChunk.kind == "book", SearchChunk.source_id == doc_id))
    rows = [SearchChunk(kind="book", source_id=doc.id, user_id=doc.user_id, title=doc.title, page=n, text=t)
            for n, t in enumerate(pages, 1) if t]
    # a scanned PDF has no text: an empty page-0 row marks it as done so it is not read again at every start
    db.add_all(rows or [SearchChunk(kind="book", source_id=doc.id, user_id=doc.user_id, title=doc.title, page=0, text="")])


@_safe
def index_sermon(db: Session, job: Transcription) -> None:
    """A finished sermon: one row per paragraph (with the second each sentence starts) plus its notes."""
    db.execute(delete(SearchChunk).where(SearchChunk.source_id == job.id))
    if job.status != "done":
        return
    segments = job.segments or []
    for para in merge.group_paragraphs(segments):
        times, offset = [], 0
        for seg in segments[para["first"]:para["last"] + 1]:
            times.append([offset, seg["start"]])
            offset += len(seg["text"]) + 1  # paragraphs join their sentences with one space
        db.add(SearchChunk(kind="sermon", source_id=job.id, user_id=job.user_id, title=job.title,
                           start=para["start"], text=para["text"], times=times))
    for note in job.notes or []:
        if (note.get("body") or "").strip():
            db.add(SearchChunk(kind="note", source_id=job.id, item_id=note.get("id"), user_id=job.user_id,
                               title=job.title, start=note.get("time") or 0, text=note["body"].strip()))


@_safe
def index_note(db: Session, note: Note) -> None:
    db.execute(delete(SearchChunk).where(SearchChunk.item_id == note.id))
    if note.deleted or not note.body.strip():
        return
    doc = db.get(Document, note.document_id)
    db.add(SearchChunk(kind="note", source_id=note.document_id, item_id=note.id, user_id=note.user_id,
                       title=doc.title if doc else "", page=note.page, text=note.body.strip()))


@_safe
def remove_source(db: Session, source_id: str) -> None:
    db.execute(delete(SearchChunk).where(SearchChunk.source_id == source_id))


def backfill() -> None:
    """Indexes whatever is not indexed yet: everything on the first start, then only new things."""
    with SessionLocal() as db:
        for doc_id in db.scalars(select(Document.id).where(or_(Document.pages == 0, ~exists().where(
                SearchChunk.kind == "book", SearchChunk.source_id == Document.id)))).all():
            index_document(db, doc_id)
        for job in db.scalars(select(Transcription).where(Transcription.status == "done",
                                                          ~exists().where(SearchChunk.source_id == Transcription.id))).all():
            index_sermon(db, job)
        for note in db.scalars(select(Note).where(Note.deleted.is_(False), Note.body != "",
                                                  ~exists().where(SearchChunk.item_id == Note.id))).all():
            index_note(db, note)
    log.info("search backfill finished")


def index_document_later(doc_id: str) -> None:
    """Upload returns at once; the pages are read in the background (big books take a few seconds)."""
    def run():
        with SessionLocal() as db:
            index_document(db, doc_id)
    threading.Thread(target=run, daemon=True).start()
