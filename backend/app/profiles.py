"""Account profiles and snapshots of explicitly saved flight searches."""
from datetime import datetime
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from . import search_store
from .flight_schemas import ArchivedSearch, SearchArchive
from .flights import get_session
from .accounts import SignedIn, profile_id, require_json_write
from .storage import connect, storage_error

router = APIRouter(prefix="/api/profile", tags=["Profil podróżnika"])


class ProfileName(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)


class SearchRef(BaseModel):
    search_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class SearchSnapshot(BaseModel):
    id: UUID
    created_at: datetime
    result: ArchivedSearch


class TripSummary(BaseModel):
    id: UUID
    origin: str
    destination: str
    start_date: str | None
    end_date: str | None


class Profile(BaseModel):
    display_name: str
    searches: list[SearchSnapshot]
    trips: list[TripSummary]


@router.get("", response_model=Profile)
def get_profile(account: SignedIn):
    try:
        with connect() as conn:
            owner = profile_id(conn, account.id)
            searches = conn.execute(
                """SELECT id, created_at, snapshot FROM saved_searches
                   WHERE profile_id = %s ORDER BY created_at DESC, id DESC""", (owner,)
            ).fetchall()
            trips = conn.execute(
                """SELECT id, origin, destination, start_date::text, end_date::text FROM trips
                   WHERE profile_id = %s ORDER BY created_at DESC, id DESC""", (owner,)
            ).fetchall()
        return Profile(
            display_name=account.display_name,
            searches=[SearchSnapshot(id=id_, created_at=created_at, result=snapshot)
                      for id_, created_at, snapshot in searches],
            trips=[TripSummary(id=id_, origin=origin, destination=destination, start_date=start, end_date=end)
                   for id_, origin, destination, start, end in trips],
        )
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


@router.get("/overview")
def overview(account: SignedIn):
    try:
        with connect() as conn:
            owner = profile_id(conn, account.id)
            rows = conn.execute("""
                SELECT id, created_at, snapshot->>'origin_iata', snapshot->>'destination_iata',
                       snapshot->>'month', snapshot->>'mode', snapshot#>>'{items,0,departure_date}',
                       snapshot#>>'{items,0,return_date}', snapshot->>'adults', snapshot->>'currency'
                FROM saved_searches WHERE profile_id=%s ORDER BY created_at DESC, id DESC
            """, (owner,)).fetchall()
            trips = conn.execute("""
                SELECT id, origin, destination, start_date::text, end_date::text
                FROM trips WHERE profile_id=%s ORDER BY created_at DESC, id DESC
            """, (owner,)).fetchall()
        return {"display_name": account.display_name,
                "searches": [dict(id=i, created_at=created, origin=o, destination=d,
                                  term=f"{start} – {end}" if mode == "exact" and start else month,
                                  adults=adults, currency=currency)
                             for i, created, o, d, month, mode, start, end, adults, currency in rows],
                "trips": [TripSummary(id=i, origin=o, destination=d, start_date=start, end_date=end)
                          for i, o, d, start, end in trips]}
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


@router.get("/searches/{snapshot_id}", response_model=ArchivedSearch)
def archived_search(snapshot_id: UUID, account: SignedIn):
    try:
        with connect() as conn:
            row = conn.execute("""SELECT snapshot FROM saved_searches
                WHERE id=%s AND profile_id=%s""", (snapshot_id, profile_id(conn, account.id))).fetchone()
    except psycopg.Error as exc:
        raise storage_error(exc) from exc
    if not row:
        raise HTTPException(404, "Nie znaleziono zapisanego wyszukiwania.")
    return row[0]


@router.post("/name", response_model=ProfileName, dependencies=[Depends(require_json_write)])
def rename_profile(request: ProfileName, account: SignedIn):
    name = request.display_name.strip()
    if not name:
        raise HTTPException(422, "Wpisz nazwę profilu.")
    try:
        with connect() as conn:
            owner = profile_id(conn, account.id)
            conn.execute("UPDATE traveler_profiles SET display_name = %s WHERE id = %s", (name, owner))
        return ProfileName(display_name=name)
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


def store_search(user_id: UUID, result: ArchivedSearch) -> SearchSnapshot:
    try:
        with connect() as conn:
            owner = profile_id(conn, user_id)
            conn.execute(
                """INSERT INTO saved_searches (profile_id, search_id, snapshot)
                   VALUES (%s, %s, %s) ON CONFLICT (profile_id, search_id) DO UPDATE SET snapshot = EXCLUDED.snapshot""",
                (owner, result.search_id, Jsonb(result.model_dump(mode="json"))),
            )
            id_, created, snapshot = conn.execute(
                """SELECT id, created_at, snapshot FROM saved_searches WHERE profile_id = %s AND search_id = %s""",
                (owner, result.search_id),
            ).fetchone()
        return SearchSnapshot(id=id_, created_at=created, result=snapshot)
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


@router.post("/searches", response_model=SearchSnapshot, dependencies=[Depends(require_json_write)])
async def save_search(request: SearchRef, account: SignedIn):
    result = await get_session(request.search_id)
    outbound = await search_store.get(f"archive:outbound:{request.search_id}")
    returning = await search_store.get(f"archive:returning:{request.search_id}")
    hotels = await search_store.get(f"archive:hotels:{request.search_id}")
    dates = (outbound or returning or {}).get("dates", {})
    term = next((item for item in result.items if item.departure_date.isoformat() == dates.get("departure_date")
                 and item.return_date.isoformat() == dates.get("return_date")), None)
    archive = SearchArchive(
        term=term, outbound=outbound["details"] if outbound else None,
        returning=returning["details"] if returning and returning["dates"] == dates else None, hotels=hotels,
    )
    # Archived views never expose reusable lookup identifiers from temporary sessions.
    for details in (archive.outbound, archive.returning):
        if details:
            for option in details.options:
                option.departure_token = None
                option.offer_ref = None
    if archive.hotels:
        for item in archive.hotels.compared:
            for hotel in [item.hotel, *item.alternatives]:
                if hotel:
                    hotel.offer_ref = None
    snapshot = ArchivedSearch(**result.model_dump(), archive=archive)
    return await run_in_threadpool(store_search, account.id, snapshot)

