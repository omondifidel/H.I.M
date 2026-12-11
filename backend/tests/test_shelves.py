"""Library shelves: sections, PDF-or-book by page count, and sermon listening progress. Plain SQLite, always runs."""
import os
import asyncio
import io
import zipfile
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://u:p@localhost/x")  # the app engine is never used here
os.environ.setdefault("SECRET_KEY", "test")

import pytest  # noqa: E402
from fastapi import UploadFile  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.core.errors import BadRequest, Invalid  # noqa: E402
from app.core.storage import LocalStorage  # noqa: E402
from app.modules.auth.groups import group_names_for  # noqa: E402
from app.modules.auth.models import Group, GroupMember, User  # noqa: E402
from app.modules.library import service as library  # noqa: E402
from app.modules.library.models import Document, DocumentShare  # noqa: E402
from app.modules.library.schemas import DocumentPatch  # noqa: E402
from app.modules.search import index as search_index  # noqa: E402
from app.modules.notifications import models as _notifications  # noqa: E402,F401
from app.modules.search import models as _search  # noqa: E402,F401
from app.modules.transcription import service as sermons  # noqa: E402
from app.modules.transcription.models import Transcription  # noqa: E402
from app.modules.transcription.schemas import PositionIn  # noqa: E402
from app.modules.usage import models as _usage  # noqa: E402,F401


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(engine, expire_on_commit=False)()
    pastor = User(id="u-pastor", email="p@x", pw_hash="x", apps=["library", "transcribe"])
    member = User(id="u-member", email="m@x", pw_hash="x", apps=["library"])
    session.add_all([pastor, member,
                     Document(id="d-short", user_id=pastor.id, title="Am I born again.pdf", size=1, pages=8),
                     Document(id="d-long", user_id=pastor.id, title="The Name of Jesus.pdf", size=1, pages=112),
                     DocumentShare(document_id="d-short", kind="all", target_id=""),
                     Transcription(id="t-done", user_id=pastor.id, title="Prayer Code", original_name="a.mp3", size=1,
                                   status="done", has_audio=True, duration=600),
                     Transcription(id="t-busy", user_id=pastor.id, title="Still working", original_name="b.mp3", size=1,
                                   status="processing", has_audio=True, duration=0)])
    session.commit()
    yield session, pastor, member
    session.close()


def test_short_teachings_are_pdfs_and_long_ones_books(db):
    session, pastor, member = db
    kinds = {d.id: d.kind for d in library.list_documents(session, pastor)}
    assert kinds == {"d-short": "pdf", "d-long": "book"}
    assert [d.id for d in library.list_documents(session, member)] == ["d-short"]  # only what is shared


def test_group_shared_books_are_named_for_members_and_owners(db):
    session, pastor, member = db
    group = Group(id="g-warfare", name="Warfare")
    session.add(group)
    session.add_all([
        GroupMember(group_id=group.id, user_id=pastor.id),
        GroupMember(group_id=group.id, user_id=member.id),
        DocumentShare(document_id="d-long", kind="group", target_id=group.id),
    ])
    session.commit()

    member_docs = {doc.id: doc for doc in library.list_documents(session, member)}
    pastor_docs = {doc.id: doc for doc in library.list_documents(session, pastor)}
    assert member_docs["d-long"].shared is True
    assert member_docs["d-long"].shared_groups == ["Warfare"]
    assert pastor_docs["d-long"].shared is False
    assert pastor_docs["d-long"].shared_groups == ["Warfare"]
    assert group_names_for(session, member) == ["Warfare"]


def test_owner_sorts_into_a_known_section_only(db):
    session, pastor, member = db
    out = library.patch_document(session, pastor, "d-short", DocumentPatch(section="Prayer and Intercession"))
    assert out.section == "Prayer and Intercession"
    with pytest.raises(Invalid):
        library.patch_document(session, pastor, "d-short", DocumentPatch(section="Made up"))
    with pytest.raises(Exception):  # a reader it was shared with may not re-sort the owner's PDF
        library.patch_document(session, member, "d-short", DocumentPatch(section="Faith"))
    out = library.patch_document(session, pastor, "d-short", DocumentPatch(
        groups=["Warfare / Men", "Intercession / Family"], kind="notes"))
    assert (out.groups, out.kind) == (["Intercession / Family", "Warfare / Men"], "notes")  # kept in list order
    with pytest.raises(Invalid):
        library.patch_document(session, pastor, "d-short", DocumentPatch(groups=["Made up"]))


def test_sermon_progress_is_per_listener_and_capped(db):
    session, pastor, member = db
    assert [c.id for c in sermons.sermon_cards(session, member)] == ["t-done"]  # unfinished jobs stay hidden
    sermons.save_position(session, member, "t-done", PositionIn(position=125.5))
    sermons.save_position(session, member, "t-done", PositionIn(position=9999))  # past the end -> the end
    assert sermons.sermon_cards(session, member)[0].position == 600
    assert sermons.sermon_cards(session, pastor)[0].position == 0  # the pastor has not listened


def _epub_bytes():
    files = {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": (
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/book.opf"/></rootfiles></container>'
        ),
        "OEBPS/book.opf": (
            '<package xmlns="http://www.idpf.org/2007/opf">'
            '<manifest><item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="one" href="one.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="two" href="two.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="cover" linear="no"/><itemref idref="one"/><itemref idref="two"/></spine></package>'
        ),
        "OEBPS/cover.xhtml": "<html><body><p>Cover text is not part of the linear reading sequence.</p></body></html>",
        "OEBPS/one.xhtml": "<html><body><h1>First</h1><p>First chapter text.</p><script>hidden</script></body></html>",
        "OEBPS/two.xhtml": "<html><body><p>Second chapter text.</p></body></html>",
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("mimetype", files.pop("mimetype"), compress_type=zipfile.ZIP_STORED)
        for path, content in files.items():
            archive.writestr(path, content)
    return output.getvalue()


def test_epub_upload_indexes_chapters_and_serves_epub_format(db, tmp_path, monkeypatch):
    session, pastor, _ = db
    storage = LocalStorage(Path(tmp_path))
    monkeypatch.setattr(library, "settings", replace(library.settings, storage_dir=Path(tmp_path)))
    monkeypatch.setattr(library, "get_storage", lambda: storage)
    monkeypatch.setattr(search_index, "get_storage", lambda: storage)
    monkeypatch.setattr(search_index, "index_document_later", lambda _: None)

    doc = asyncio.run(library.create_document(
        session, pastor, UploadFile(filename="sample.epub", file=io.BytesIO(_epub_bytes()))
    ))
    search_index.index_document(session, doc.id)

    out = library.to_out(session, pastor, doc)
    rows = session.query(_search.SearchChunk).filter_by(source_id=doc.id, kind="book").order_by(
        _search.SearchChunk.page
    ).all()
    key, media_type = library.file_for_download(session, pastor, doc.id)
    assert (out.format, out.kind, out.pages) == ("epub", "book", 3)
    assert [row.text for row in rows] == ["First First chapter text.", "Second chapter text."]
    assert [row.page for row in rows] == [2, 3]
    assert key == f"epub/{doc.id}.epub"
    assert media_type == "application/epub+zip"


def test_invalid_epub_upload_is_rejected(db, tmp_path, monkeypatch):
    session, pastor, _ = db
    monkeypatch.setattr(library, "settings", replace(library.settings, storage_dir=Path(tmp_path)))
    with pytest.raises(BadRequest, match="invalid or could not be opened"):
        asyncio.run(library.create_document(
            session, pastor, UploadFile(filename="broken.epub", file=io.BytesIO(b"PKnot an epub"))
        ))
