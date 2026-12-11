import datetime as dt
import hashlib
import hmac
import logging
import re
import secrets
import smtplib
import ssl
import uuid
from email.message import EmailMessage
from urllib.parse import quote, urlparse

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import APPS, settings
from app.core.errors import Conflict, Forbidden, Invalid, ServiceUnavailable, Unauthorized
from app.core.security import hash_password, make_token, verify_password
from app.core.utils import as_utc, utcnow
from app.modules.auth.models import Invite, PasswordResetToken, User
from app.modules.auth.schemas import AuthOut, Credentials, MeOut, PasswordChange, PasswordResetComplete, UserOut

logger = logging.getLogger(__name__)
PASSWORD_RESET_MESSAGE = "If an account exists for that email, a password reset link will be sent."
PASSWORD_RESET_LIFETIME = dt.timedelta(minutes=30)

HOMES = {"library": "/", "transcribe": "/transcribe/"}


def user_apps(user: User) -> list[str]:
    """Admins can open every app; everyone else only the apps they were given."""
    if user.role == "admin":
        return list(APPS)
    return [a for a in APPS if a in (user.apps or [])]


def home_for(user: User) -> str:
    if user.role == "admin":
        return "/admin/"
    for app in APPS:
        if app in user_apps(user):
            return HOMES[app]
    return "/"


def user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, role=user.role, apps=user_apps(user), is_active=user.is_active)


def me(user: User) -> MeOut:
    return MeOut(user=user_out(user), home=home_for(user))


def _auth_out(user: User) -> AuthOut:
    return AuthOut(token=make_token(user.id), user=user_out(user), home=home_for(user))


def register(db: Session, creds: Credentials) -> AuthOut:
    email = creds.email.strip().lower()
    if len(creds.password) < 8 or "@" not in email:
        raise Invalid("Use a valid email and a password of 8+ characters")
    if db.scalar(select(User).where(User.email == email)):
        raise Conflict("Email already registered")

    role, apps = "user", list(settings.default_apps)
    invite = db.scalar(select(Invite).where(Invite.email == email, Invite.used_at.is_(None)))
    if invite:
        role, apps = invite.role, list(invite.apps or [])
        invite.used_at = utcnow()
    elif email in settings.admin_emails:
        pass  # promoted below
    elif not (settings.invite_code and hmac.compare_digest(creds.invite_code.encode(), settings.invite_code.encode())):
        raise Forbidden("Invalid invite code")
    if email in settings.admin_emails:
        role = "admin"

    user = User(email=email, pw_hash=hash_password(creds.password), role=role, apps=apps)
    db.add(user)
    db.commit()
    return _auth_out(user)


def login(db: Session, creds: Credentials) -> AuthOut:
    user = db.scalar(select(User).where(User.email == creds.email.strip().lower()))
    if not user or not verify_password(creds.password, user.pw_hash):
        raise Unauthorized("Wrong email or password")
    if not user.is_active:
        raise Forbidden("This account has been disabled")
    if user.email in settings.admin_emails and user.role != "admin":
        user.role = "admin"
    user.last_login_at = utcnow()
    db.commit()
    return _auth_out(user)


def change_password(user: User, change: PasswordChange, db: Session) -> None:
    if not verify_password(change.current_password, user.pw_hash):
        raise Unauthorized("Current password is incorrect")
    if len(change.new_password) < 8:
        raise Invalid("New password must be at least 8 characters")
    if change.current_password == change.new_password:
        raise Invalid("Choose a new password different from your current one")
    user.pw_hash = hash_password(change.new_password)
    db.commit()


def _password_reset_url(token: str) -> str:
    parsed = urlparse(settings.public_app_url)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise ServiceUnavailable("Password reset email is not configured on this server.")
    return f"{settings.public_app_url.rstrip('/')}/reset-password/?token={quote(token, safe='')}"


def _send_password_reset_email(email: str, link: str) -> None:
    if not settings.smtp_host or not settings.smtp_from:
        raise ServiceUnavailable("Password reset email is not configured on this server.")
    if settings.smtp_username and not settings.smtp_password:
        raise ServiceUnavailable("Password reset email is not configured on this server.")

    message = EmailMessage()
    message["Subject"] = "Reset your HIM Library password"
    message["From"] = settings.smtp_from
    message["To"] = email
    message.set_content(
        "We received a request to reset your HIM Library password.\n\n"
        f"Use this link within 30 minutes:\n{link}\n\n"
        "If you did not request this, you can ignore this email."
    )

    if settings.smtp_use_ssl:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=ssl.create_default_context(), timeout=20) as smtp:
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)
    else:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)


def request_password_reset(db: Session, email: str) -> dict[str, str]:
    normalized = email.strip().lower()
    if len(normalized) > 255 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
        raise Invalid("Enter a valid email address.")
    if not settings.smtp_host or not settings.smtp_from or not settings.public_app_url:
        raise ServiceUnavailable("Password reset email is not configured on this server.")

    user = db.scalar(select(User).where(User.email == normalized, User.is_active.is_(True)))
    if user is None:
        return {"message": PASSWORD_RESET_MESSAGE}

    now = utcnow()
    active = db.scalar(
        select(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .order_by(PasswordResetToken.created_at.desc())
        .limit(1)
    )
    if active:
        return {"message": PASSWORD_RESET_MESSAGE}

    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw_token = secrets.token_urlsafe(32)
    reset = PasswordResetToken(
        user_id=user.id,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        expires_at=now + PASSWORD_RESET_LIFETIME,
    )
    db.add(reset)
    db.commit()

    try:
        _send_password_reset_email(normalized, _password_reset_url(raw_token))
    except (OSError, smtplib.SMTPException, ServiceUnavailable):
        logger.exception("Could not deliver password reset email")
        reset.used_at = utcnow()
        db.commit()
        raise ServiceUnavailable("Could not send the password reset email. Try again later.")
    return {"message": PASSWORD_RESET_MESSAGE}


def reset_password(db: Session, data: PasswordResetComplete) -> None:
    token_hash = hashlib.sha256(data.token.encode("utf-8")).hexdigest()
    reset = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash))
    now = utcnow()
    if not reset or reset.used_at is not None or as_utc(reset.expires_at) <= now:
        raise Invalid("This reset link is invalid or has expired.")

    user = db.get(User, reset.user_id)
    if not user or not user.is_active:
        raise Invalid("This reset link is invalid or has expired.")

    user.pw_hash = hash_password(data.new_password)
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    db.commit()


def sync_admins(db: Session) -> None:
    """At startup, make sure everyone listed in ADMIN_EMAILS is an admin."""
    if not settings.admin_emails:
        return
    for user in db.scalars(select(User).where(User.email.in_(settings.admin_emails))).all():
        if user.role != "admin" or not user.is_active:
            user.role, user.is_active = "admin", True
    db.commit()
