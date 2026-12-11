import datetime as dt
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    size: int
    created_at: dt.datetime
    last_page: int
    last_paragraph: int
    shared: bool = False  # true when somebody else owns it and shared it with you
    shared_groups: list[str] = Field(default_factory=list)
    section: str = ""
    groups: list[str] = []
    pages: int = 0  # 0 = not read yet
    author: str = ""
    kind: str = "pdf"  # "pdf" (short teaching), "book" (more than BOOK_PAGES pages), "sermon" or "notes"
    format: str = "pdf"


class PassageOut(BaseModel):
    document_id: str
    title: str
    page: int
    text: str
    key: str


class DocumentPatch(BaseModel):
    section: Optional[str] = None
    author: Optional[str] = None
    kind: Optional[str] = None
    groups: Optional[list[str]] = None


class ProgressIn(BaseModel):
    page: int
    paragraph: int


class NoteIn(BaseModel):
    document_id: str
    page: int
    paragraph: Optional[int] = None
    body: str = ""
    updated_at: dt.datetime
    deleted: bool = False


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    document_id: str
    page: int
    paragraph: Optional[int] = None
    body: str
    updated_at: dt.datetime
    deleted: bool
