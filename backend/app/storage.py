import os
from uuid import UUID

import psycopg
from fastapi import HTTPException

def connect():
    try:
        return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=4)
    except (KeyError, psycopg.Error, ValueError) as exc:
        raise HTTPException(503, "Baza zapisanych podróży jest niedostępna.") from exc


def storage_error(exc: psycopg.Error) -> HTTPException:
    if isinstance(exc, (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn)):
        return HTTPException(503, "Uruchom migracje bazy TravelCrew.")
    return HTTPException(503, "Nie udało się odczytać lub zapisać danych.")


def require_trip_access(conn, trip_id: UUID, user_id: UUID, *, lock: bool = False) -> None:
    query = """
        SELECT t.id FROM trips t JOIN traveler_profiles p ON p.id = t.profile_id
        WHERE t.id = %s AND p.user_id = %s
    """
    if lock:
        query += " FOR UPDATE OF t"
    if conn.execute(query, (trip_id, user_id)).fetchone() is None:
        raise HTTPException(404, "Nie znaleziono zapisanej podróży.")
