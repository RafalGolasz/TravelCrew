"""Email and password accounts with server-side sessions."""
import os
import re
from hashlib import scrypt, sha256
from hmac import compare_digest
from secrets import token_bytes, token_hex
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from .storage import connect, storage_error

router = APIRouter(prefix="/api/auth", tags=["Konto użytkownika"])
COOKIE = "travelcrew_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
SessionToken = Annotated[str | None, Cookie(alias=COOKIE)]
LegacyToken = Annotated[str | None, Header(alias="X-TravelCrew-Legacy")]
_TOKEN = re.compile(r"[a-f0-9]{64}")


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email", mode="before")
    @classmethod
    def email_format(cls, value):
        if not isinstance(value, str):
            raise ValueError("Wpisz poprawny adres e-mail")
        value = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9-]{2,63}", value):
            raise ValueError("Wpisz poprawny adres e-mail")
        return value


class Registration(Credentials):
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=256)

    @field_validator("display_name", mode="before")
    @classmethod
    def clean_name(cls, value):
        return value.strip() if isinstance(value, str) else value


class Account(BaseModel):
    id: UUID
    email: str
    display_name: str


def trusted_web_origins() -> list[str]:
    configured = os.getenv("APP_ORIGIN")
    if configured:
        return [configured.rstrip("/")]
    return [f"http://{host}:{port}" for host in ("127.0.0.1", "localhost") for port in (5173, 4173)]


def require_json_write(request: Request) -> None:
    origin = request.headers.get("origin")
    allowed = {*trusted_web_origins(), f"{request.url.scheme}://{request.url.netloc}"}
    if origin and origin.rstrip("/") not in allowed:
        raise HTTPException(403, "Niedozwolone pochodzenie żądania.")
    if not request.headers.get("content-type", "").split(";", 1)[0].lower() == "application/json":
        raise HTTPException(415, "Oczekiwano danych JSON.")


def digest(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def derive(password: str, salt: bytes) -> str:
    return scrypt(password.encode("utf-8"), salt=salt, n=2**17, r=8, p=1,
                  maxmem=256 * 1024 * 1024, dklen=64).hex()


def hash_password(password: str) -> str:
    salt = token_bytes(16)
    return f"scrypt:{salt.hex()}:{derive(password, salt)}"


def verify_password(password: str, encoded: str | None) -> bool:
    salt = bytes(16)
    expected = "0" * 128
    if encoded:
        try:
            scheme, raw_salt, expected = encoded.split(":")
            salt = bytes.fromhex(raw_salt)
            if scheme != "scrypt" or len(salt) != 16 or len(expected) != 128:
                return False
        except ValueError:
            return False
    return compare_digest(derive(password, salt), expected) and encoded is not None


def rate_limit(request: Request, action: str, email: str) -> None:
    address = request.client.host if request.client else "unknown"
    limits = [(f"{action}:ip:{address}", 12 if action == "register" else 50)]
    if action == "login":
        limits.append((f"{action}:account:{address}:{email}", 8))
    denied = False
    try:
        with connect() as conn:
            conn.execute("DELETE FROM auth_attempts WHERE expires_at <= now()")
            for key, limit in limits:
                (attempts,) = conn.execute(
                    """INSERT INTO auth_attempts (bucket, attempts, expires_at)
                       VALUES (%s, 1, now() + interval '15 minutes')
                       ON CONFLICT (bucket) DO UPDATE SET attempts = auth_attempts.attempts + 1
                       RETURNING attempts""", (digest(key),),
                ).fetchone()
                denied |= attempts > limit
    except psycopg.Error as exc:
        raise storage_error(exc) from exc
    if denied:
        raise HTTPException(429, "Zbyt wiele prób. Spróbuj ponownie za 15 minut.", headers={"Retry-After": "900"})


def current_account(token: SessionToken = None) -> Account:
    if not token or not _TOKEN.fullmatch(token):
        raise HTTPException(401, "Zaloguj się, aby otworzyć profil.")
    try:
        with connect() as conn:
            row = conn.execute(
                """SELECT u.id, u.email, p.display_name
                   FROM account_sessions s JOIN users u ON u.id = s.user_id
                   JOIN traveler_profiles p ON p.user_id = u.id
                   WHERE s.digest = %s AND s.expires_at > now()""", (digest(token),)
            ).fetchone()
    except psycopg.Error as exc:
        raise storage_error(exc) from exc
    if row is None:
        raise HTTPException(401, "Zaloguj się ponownie.")
    return Account(id=row[0], email=row[1], display_name=row[2])


SignedIn = Annotated[Account, Depends(current_account)]


def profile_id(conn, user_id: UUID) -> UUID:
    row = conn.execute("SELECT id FROM traveler_profiles WHERE user_id = %s", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(401, "Profil konta jest niedostępny.")
    return row[0]


def legacy_profile(conn, token: str | None) -> UUID | None:
    if not token or not _TOKEN.fullmatch(token):
        return None
    row = conn.execute(
        "SELECT id FROM traveler_profiles WHERE token_digest = %s AND user_id IS NULL FOR UPDATE", (digest(token),)
    ).fetchone()
    return row[0] if row else None


def update_cookie(response: Response, request: Request, token: str) -> None:
    secure = request.url.scheme == "https" or (os.getenv("APP_ORIGIN") or "").startswith("https://")
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=secure, samesite="strict")


def create_session(conn, account: Account, previous: str | None) -> str:
    conn.execute("DELETE FROM account_sessions WHERE expires_at <= now()")
    if previous and _TOKEN.fullmatch(previous):
        conn.execute("DELETE FROM account_sessions WHERE digest = %s", (digest(previous),))
    token = token_hex(32)
    conn.execute("""INSERT INTO account_sessions (digest, user_id, expires_at)
                    VALUES (%s, %s, now() + %s * interval '1 second')""",
                 (digest(token), account.id, SESSION_SECONDS))
    return token


@router.post("/register", response_model=Account, status_code=201, dependencies=[Depends(require_json_write)])
def register(data: Registration, request: Request, response: Response,
             previous: SessionToken = None, legacy: LegacyToken = None):
    rate_limit(request, "register", data.email)
    encoded = hash_password(data.password)
    try:
        with connect() as conn:
            row = conn.execute(
                """INSERT INTO users (email, password_hash) VALUES (%s, %s)
                   ON CONFLICT (email) DO NOTHING RETURNING id""", (data.email, encoded)
            ).fetchone()
            if row is None:
                raise HTTPException(409, "Konto z tym adresem już istnieje.")
            account = Account(id=row[0], email=data.email, display_name=data.display_name)
            old = legacy_profile(conn, legacy)
            if old:
                conn.execute(
                    "UPDATE traveler_profiles SET user_id = %s, display_name = %s, token_digest = NULL WHERE id = %s",
                    (account.id, account.display_name, old),
                )
                conn.execute("UPDATE trips SET user_id = %s WHERE profile_id = %s AND user_id IS NULL",
                             (account.id, old))
            else:
                conn.execute("INSERT INTO traveler_profiles (user_id, display_name) VALUES (%s, %s)",
                             (account.id, account.display_name))
            token = create_session(conn, account, previous)
    except psycopg.Error as exc:
        raise storage_error(exc) from exc
    update_cookie(response, request, token)
    return account


@router.post("/login", response_model=Account, dependencies=[Depends(require_json_write)])
def login(data: Credentials, request: Request, response: Response,
          previous: SessionToken = None, legacy: LegacyToken = None):
    rate_limit(request, "login", data.email)
    try:
        with connect() as conn:
            row = conn.execute(
                """SELECT u.id, u.password_hash, p.display_name FROM users u
                   JOIN traveler_profiles p ON u.id = p.user_id WHERE u.email = %s""", (data.email,)
            ).fetchone()
            if not verify_password(data.password, row[1] if row else None):
                raise HTTPException(401, "Nieprawidłowy e-mail lub hasło.")
            account = Account(id=row[0], email=data.email, display_name=row[2])
            old = legacy_profile(conn, legacy)
            if old:
                owner = profile_id(conn, account.id)
                conn.execute("UPDATE trips SET profile_id = %s, user_id = %s WHERE profile_id = %s",
                             (owner, account.id, old))
                conn.execute(
                    """INSERT INTO saved_searches (profile_id, search_id, created_at, snapshot)
                       SELECT %s, search_id, created_at, snapshot FROM saved_searches WHERE profile_id = %s
                       ON CONFLICT (profile_id, search_id) DO NOTHING""", (owner, old)
                )
                conn.execute("UPDATE traveler_profiles SET token_digest = NULL WHERE id = %s", (old,))
            token = create_session(conn, account, previous)
    except psycopg.Error as exc:
        raise storage_error(exc) from exc
    update_cookie(response, request, token)
    return account


@router.get("/session", response_model=Account)
def session(account: SignedIn):
    return account


@router.post("/logout", status_code=204, dependencies=[Depends(require_json_write)])
def logout(response: Response, token: SessionToken = None):
    try:
        if token and _TOKEN.fullmatch(token):
            with connect() as conn:
                conn.execute("DELETE FROM account_sessions WHERE digest = %s", (digest(token),))
    except psycopg.Error as exc:
        raise storage_error(exc) from exc
    response.delete_cookie(COOKIE, httponly=True, samesite="strict")

