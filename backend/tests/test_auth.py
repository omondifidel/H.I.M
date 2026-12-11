"""Authentication services: password changes are available only to the account owner."""
import datetime as dt
import hashlib
import os
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("DATABASE_URL", "postgresql://u:p@localhost/x")
os.environ.setdefault("SECRET_KEY", "test")

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.core.errors import Invalid, ServiceUnavailable, Unauthorized  # noqa: E402
from app.core.security import hash_password, verify_password  # noqa: E402
from app.core.utils import utcnow  # noqa: E402
from app.modules.auth import service  # noqa: E402
from app.modules.auth.models import PasswordResetToken, User  # noqa: E402
from app.modules.auth.schemas import PasswordChange, PasswordResetComplete  # noqa: E402


@pytest.fixture()
def db_user():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(engine, expire_on_commit=False)()
    user = User(id="user-1", email="reader@example.com", pw_hash=hash_password("current-pass"))
    session.add(user)
    session.commit()
    yield session, user
    session.close()


def test_change_password_verifies_old_password_and_saves_new_one(db_user):
    db, user = db_user

    service.change_password(user, PasswordChange(current_password="current-pass", new_password="new-password"), db)

    assert verify_password("new-password", user.pw_hash)
    assert not verify_password("current-pass", user.pw_hash)


def test_change_password_rejects_wrong_current_password(db_user):
    db, user = db_user
    original_hash = user.pw_hash

    with pytest.raises(Unauthorized):
        service.change_password(user, PasswordChange(current_password="wrong-pass", new_password="new-password"), db)

    assert user.pw_hash == original_hash


@pytest.mark.parametrize("new_password", ["short", "current-pass"])
def test_change_password_rejects_weak_or_unchanged_password(db_user, new_password):
    db, user = db_user
    original_hash = user.pw_hash

    with pytest.raises(Invalid):
        service.change_password(user, PasswordChange(current_password="current-pass", new_password=new_password), db)

    assert user.pw_hash == original_hash


def test_reset_request_sends_single_use_link_and_changes_password(db_user, monkeypatch):
    db, user = db_user
    settings = replace(
        service.settings,
        smtp_host="smtp.example.com",
        smtp_from="HIM Library <no-reply@example.com>",
        public_app_url="https://library.example.com",
    )
    monkeypatch.setattr(service, "settings", settings)
    sent = []
    monkeypatch.setattr(service, "_send_password_reset_email", lambda email, link: sent.append((email, link)))

    response = service.request_password_reset(db, user.email)

    assert response["message"] == service.PASSWORD_RESET_MESSAGE
    assert len(sent) == 1
    assert sent[0][0] == user.email
    raw_token = parse_qs(urlparse(sent[0][1]).query)["token"][0]
    saved = db.query(PasswordResetToken).one()
    assert saved.token_hash != raw_token

    service.reset_password(db, PasswordResetComplete(token=raw_token, new_password="brand-new-password"))
    assert verify_password("brand-new-password", user.pw_hash)
    assert saved.used_at is not None
    with pytest.raises(Invalid, match="invalid or has expired"):
        service.reset_password(db, PasswordResetComplete(token=raw_token, new_password="another-password"))


def test_reset_request_does_not_disclose_unknown_accounts(db_user, monkeypatch):
    db, _ = db_user
    monkeypatch.setattr(
        service,
        "settings",
        replace(service.settings, smtp_host="smtp.example.com", smtp_from="no-reply@example.com",
                public_app_url="https://library.example.com"),
    )
    sent = []
    monkeypatch.setattr(service, "_send_password_reset_email", lambda *args: sent.append(args))

    response = service.request_password_reset(db, "unknown@example.com")

    assert response["message"] == service.PASSWORD_RESET_MESSAGE
    assert not sent
    assert db.query(PasswordResetToken).count() == 0


def test_reset_request_does_not_send_duplicate_active_links(db_user, monkeypatch):
    db, user = db_user
    monkeypatch.setattr(
        service,
        "settings",
        replace(service.settings, smtp_host="smtp.example.com", smtp_from="no-reply@example.com",
                public_app_url="https://library.example.com"),
    )
    sent = []
    monkeypatch.setattr(service, "_send_password_reset_email", lambda *args: sent.append(args))

    service.request_password_reset(db, user.email)
    service.request_password_reset(db, user.email)

    assert len(sent) == 1
    assert db.query(PasswordResetToken).count() == 1


def test_reset_request_requires_email_configuration(db_user, monkeypatch):
    db, user = db_user
    monkeypatch.setattr(service, "settings", replace(service.settings, smtp_host="", smtp_from="", public_app_url=""))

    with pytest.raises(ServiceUnavailable, match="not configured"):
        service.request_password_reset(db, user.email)


def test_expired_password_reset_token_is_rejected(db_user):
    db, user = db_user
    reset = PasswordResetToken(
        user_id=user.id,
        token_hash=hashlib.sha256(b"expired-token-that-is-long-enough").hexdigest(),
        expires_at=utcnow() - dt.timedelta(minutes=1),
    )
    db.add(reset)
    db.commit()

    with pytest.raises(Invalid, match="invalid or has expired"):
        service.reset_password(db, PasswordResetComplete(
            token="expired-token-that-is-long-enough",
            new_password="brand-new-password",
        ))
