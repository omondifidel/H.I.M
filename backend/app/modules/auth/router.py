from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.auth import service
from app.modules.auth.deps import current_user
from app.modules.auth.models import User
from app.modules.auth.schemas import (AuthOut, Credentials, MeOut, PasswordChange, PasswordResetComplete,
                                      PasswordResetRequest, PasswordResetRequested)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=AuthOut)
def register(creds: Credentials, db: Session = Depends(get_db)):
    return service.register(db, creds)


@router.post("/login", response_model=AuthOut)
def login(creds: Credentials, db: Session = Depends(get_db)):
    return service.login(db, creds)


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user)):
    return service.me(user)


@router.post("/password", status_code=204)
def change_password(
    change: PasswordChange,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    service.change_password(user, change, db)


@router.post("/password/reset-request", response_model=PasswordResetRequested)
def request_password_reset(data: PasswordResetRequest, db: Session = Depends(get_db)):
    return service.request_password_reset(db, data.email)


@router.post("/password/reset", status_code=204)
def reset_password(data: PasswordResetComplete, db: Session = Depends(get_db)):
    service.reset_password(db, data)
