import os
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import auth
from app.db import get_db
from app.db.models import AuditEvent, UserAccount

router = APIRouter(prefix="/auth", tags=["authentication"])
bearer = HTTPBearer(auto_error=False)
ROLES = {"admin", "doctor", "analyst"}


class AccountInput(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=256)
    role: str = "analyst"


class LoginInput(BaseModel):
    username: str
    password: str


def current_user(token: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)):
    if token is None:
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = auth.decode_access_token(token.credentials)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}) from exc
    user = db.get(UserAccount, claims.get("sub"))
    if user is None or not user.is_active or user.role != claims.get("role"):
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_roles(*roles):
    def dependency(user: UserAccount = Depends(current_user)):
        if user.role not in roles:
            raise HTTPException(403, "Insufficient role")
        return user
    return dependency


@router.post("/register", status_code=201)
def register(data: AccountInput, db: Session = Depends(get_db)):
    if os.environ.get("PREDICTMED_DISABLE_PUBLIC_REGISTRATION") == "1":
        raise HTTPException(403, "Public account registration is disabled")
    if data.role not in ROLES or data.role == "admin":
        raise HTTPException(422, "Public registration supports doctor or analyst roles")
    if db.get(UserAccount, data.username):
        raise HTTPException(409, "Account already exists")
    now = datetime.now(timezone.utc)
    account = UserAccount(username=data.username, password_hash=auth.hash_password(data.password), role=data.role, is_active=True, created_at=now, updated_at=now)
    db.add(account)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Account already exists") from exc
    return {"username": account.username, "role": account.role}


@router.post("/login")
def login(data: LoginInput, db: Session = Depends(get_db)):
    account = db.get(UserAccount, data.username)
    if account is None or not account.is_active or not auth.verify_password(data.password, account.password_hash):
        raise HTTPException(401, "Invalid username or password")
    try:
        token = auth.create_access_token(account.username, account.role)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    db.add(AuditEvent(event_id=str(uuid4()), actor=account.username, run_id=None, event_type="authentication_login", event_at=datetime.now(timezone.utc), event_metadata={"role": account.role}, outcome="success"))
    db.commit()
    return {"access_token": token, "token_type": "bearer"}


@router.get("/me")
def me(user: UserAccount = Depends(current_user)):
    return {"username": user.username, "role": user.role}


@router.post("/logout")
def logout(user: UserAccount = Depends(current_user), db: Session = Depends(get_db)):
    db.add(AuditEvent(event_id=str(uuid4()), actor=user.username, run_id=None, event_type="authentication_logout", event_at=datetime.now(timezone.utc), event_metadata={"role": user.role}, outcome="success"))
    db.commit()
    return {"logged_out": True}
