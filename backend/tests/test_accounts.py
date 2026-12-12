import os
from hashlib import sha256
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.main import app


@pytest.fixture
def database(monkeypatch):
    url = os.getenv("TRAVELCREW_TEST_DATABASE")
    if not url:
        pytest.skip("Wymaga odizolowanej bazy testowej po migracjach.")
    monkeypatch.setenv("DATABASE_URL", url)
    return url


def test_register_and_restore_legacy_profile_across_devices(database):
    legacy = uuid4().hex + uuid4().hex
    search_id = uuid4().hex
    with psycopg.connect(database) as conn:
        (profile,) = conn.execute(
            "INSERT INTO traveler_profiles (token_digest) VALUES (%s) RETURNING id",
            (sha256(legacy.encode()).hexdigest(),),
        ).fetchone()
        conn.execute("INSERT INTO saved_searches (profile_id, search_id, snapshot) VALUES (%s, %s, %s)", (
            profile, search_id, Jsonb({
                "search_id": search_id, "origin_iata": "KTW", "destination_iata": "BCN", "month": "2027-05",
                "adults": 2, "currency": "PLN", "fetched_at": "2026-11-28T08:00:00Z",
                "request_count": 0, "items": [],
            }),
        ))
    credentials = {"email": f"{uuid4().hex}@example.test", "password": "long-passphrase-123"}
    first = TestClient(app)
    assert first.get("/api/profile", headers={"X-TravelCrew-Profile": legacy}).status_code == 401
    create = first.post("/api/auth/register", json={**credentials, "display_name": "Ola"},
                        headers={"X-TravelCrew-Legacy": legacy})
    assert create.status_code == 201, create.text
    assert "HttpOnly" in create.headers["set-cookie"]
    assert "SameSite=strict" in create.headers["set-cookie"]
    assert create.headers["cache-control"] == "no-store"
    assert first.get("/api/profile").json()["searches"][0]["result"]["search_id"] == search_id
    duplicate = first.post("/api/auth/register", json={**credentials, "display_name": "Ola"})
    assert duplicate.status_code == 409

    second = TestClient(app)
    assert second.get("/api/auth/session").status_code == 401
    failed = second.post("/api/auth/login", json={**credentials, "password": "wrong"})
    assert failed.status_code == 401
    assert second.post("/api/auth/login", json={**credentials, "email": credentials["email"].upper()}).status_code == 200
    assert second.get("/api/profile").json()["searches"][0]["result"]["search_id"] == search_id

    session = second.cookies.get("travelcrew_session")
    assert second.post("/api/auth/logout", json={}).status_code == 204
    replay = TestClient(app)
    replay.cookies["travelcrew_session"] = session
    assert replay.get("/api/profile").status_code == 401
    assert first.get("/api/profile").status_code == 200
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT token_digest FROM traveler_profiles WHERE id = %s", (profile,)).fetchone() == (None,)
        (encoded,) = conn.execute("SELECT password_hash FROM users WHERE email = %s", (credentials["email"],)).fetchone()
        assert encoded.startswith("scrypt:") and credentials["password"] not in encoded


def test_account_mutations_reject_other_origins_and_hide_invalid_password(monkeypatch):
    monkeypatch.delenv("APP_ORIGIN", raising=False)
    client = TestClient(app)
    body = {"email": "person@example.test", "password": "do-not-echo", "display_name": "Ola"}
    third_party = client.post("/api/auth/register", json=body, headers={"Origin": "https://unrelated.example"})
    assert third_party.status_code == 403
    weak_password = client.post("/api/auth/register", json=body,
                                headers={"Origin": "http://127.0.0.1:5173"})
    assert weak_password.status_code == 422 and body["password"] not in weak_password.text

