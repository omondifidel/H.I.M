"""Passage ranking and whole-library selection tests; uses a temporary SQLite database."""
import os
import random

os.environ.setdefault("DATABASE_URL", "postgresql://u:p@localhost/x")
os.environ.setdefault("SECRET_KEY", "test")

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.core.errors import NotFound  # noqa: E402
from app.modules.auth.models import User  # noqa: E402
from app.modules.library import passages, service  # noqa: E402
from app.modules.library.models import Document, DocumentShare  # noqa: E402
from app.modules.notifications import models as _notifications  # noqa: E402,F401
from app.modules.search.models import SearchChunk  # noqa: E402,F401
from app.modules.transcription.models import Transcription  # noqa: E402,F401
from app.modules.usage import models as _usage  # noqa: E402,F401

ENCOURAGING = (
    "Whenever your heart grows tired, remember that you are not alone. "
    "Hope can rise again, and patient courage will help you find peace and strength."
)
DISCOURAGING = (
    "The storm was dark and cruel, and sorrow filled every room. "
    "Pain and despair seemed to follow them through each lonely day."
)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(engine, expire_on_commit=False)()
    owner = User(id="u-owner", email="owner@example.com", pw_hash="x", apps=["library"])
    reader = User(id="u-reader", email="reader@example.com", pw_hash="x", apps=["library"])
    session.add_all([
        owner,
        reader,
        Document(id="d-open", user_id=reader.id, title="Opened book.pdf", size=1, pages=80, last_page=12),
        Document(id="d-unopened", user_id=owner.id, title="Unopened book.pdf", size=1, pages=80),
        Document(id="d-private", user_id=owner.id, title="Private book.pdf", size=1, pages=80),
        DocumentShare(document_id="d-unopened", kind="user", target_id=reader.id),
    ])
    session.add_all([
        SearchChunk(kind="book", source_id="d-open", user_id=reader.id, title="Opened book.pdf", page=1, text=ENCOURAGING),
        SearchChunk(kind="book", source_id="d-unopened", user_id=owner.id, title="Unopened book.pdf", page=1, text=ENCOURAGING),
        SearchChunk(kind="book", source_id="d-private", user_id=owner.id, title="Private book.pdf", page=1, text=ENCOURAGING),
    ])
    session.commit()
    yield session, reader
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_encouraging_passages_rank_above_discouraging_text():
    positive = passages.passages_from_page(ENCOURAGING)
    negative = passages.passages_from_page(DISCOURAGING)

    assert positive
    assert negative
    assert max(map(passages.passage_quality, positive)) > max(map(passages.passage_quality, negative))
    assert passages.passages_from_page("Contents Chapter One ............ 1 Chapter Two ............ 12") == []


def test_selection_is_balanced_by_book_not_cached_page_count(monkeypatch):
    repeated = {"document_id": "d-open", "text": ENCOURAGING, "key": "open"}
    unopened = {"document_id": "d-unopened", "text": ENCOURAGING, "key": "unopened"}
    monkeypatch.setattr(passages.random, "choices", lambda population, weights, k: [population[-1]])

    selected = passages.choose_passage([repeated] * 100 + [unopened])

    assert selected["document_id"] == "d-unopened"


def test_discovery_includes_unopened_shared_books_but_not_private_books(db):
    session, reader = db
    random.seed(5)

    selected = {
        service.discover_passage(session, reader).document_id
        for _ in range(30)
    }

    assert selected == {"d-open", "d-unopened"}


def test_own_only_discovery_excludes_shared_books(db):
    session, reader = db

    selected = service.discover_passage(session, reader, own_only=True)

    assert selected.document_id == "d-open"


def test_discovery_reports_when_no_books_are_available(db):
    session, reader = db
    session.query(Document).delete()
    session.commit()

    with pytest.raises(NotFound, match="Add a book"):
        service.discover_passage(session, reader)
