"""Authentication services: password changes are available only to the account owner."""
import os

os.environ.setdefault("DATABASE_URL", "postgresql://u:p@localhost/x")
os.environ.setdefault("SECRET_KEY", "test")

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.core.errors import Invalid, Unauthorized  # noqa: E402
from app.core.security import hash_password, verify_password  # noqa: E402
from app.modules.auth import service  # noqa: E402
from app.modules.auth.models import User  # noqa: E402
from app.modules.auth.schemas import PasswordChange  # noqa: E402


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
