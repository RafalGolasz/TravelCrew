"""Versioned trip storage. Writes are explicit API actions."""
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb

from . import search_store
from .accounts import SignedIn, profile_id, require_json_write
from .storage import connect, require_trip_access, storage_error
from .offers import Quote, offer_category, refresh_quote
from .planning import budget_for, compare
from .ranking import offer_pairs, rank_style
from .planning_models import Comparison, OfferSummary, Style
from .schemas import PlanResponse, TravelRequirements, find_missing

router = APIRouter(prefix="/api/trips", tags=["Zapisane podróże"])


class SelectedOffers(TravelRequirements):
    offer_ids: list[str] = Field(default_factory=list, max_length=2)


class SaveTrip(BaseModel):
    accept_over_budget: bool = False
    requirements: SelectedOffers
    plan: str | None = Field(default=None, min_length=1, max_length=40000)
    comparison_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    selected_variant: Style | None = None


class RefreshTrip(BaseModel):
    version: int = Field(ge=1)


class ApproveVariant(RefreshTrip):
    accept_over_budget: bool = False
    variant: Style


class TripVersion(BaseModel):
    version: int
    created_at: str
    plan: PlanResponse
    offers: list[Quote]


class SavedTrip(BaseModel):
    id: UUID
    versions: list[TripVersion]


async def resolve_offers(data, *, allow_alternatives: bool = False) -> list[dict]:
    offers = []
    kinds = set()
    for offer_id in dict.fromkeys(data.offer_ids):
        entry = await search_store.get(f"quote:{offer_id}")
        if entry is None:
            raise HTTPException(422, "Wybrana oferta wygasła. Wyszukaj ją ponownie.")
        params = entry["target"]["params"]
        kind = entry["quote"]["kind"]
        if not allow_alternatives and offer_category(kind) in kinds:
            raise HTTPException(422, "Wybierz najwyżej jeden dojazd i jeden nocleg.")
        if kind == "flight":
            route = [params["departure_id"], params["arrival_id"]]
            dates = [params["outbound_date"], params["return_date"]]
        elif kind in ("car", "train"):
            route = entry["target"]["trip_route"]
            dates = [params["departure_date"], params["return_date"]]
        else:
            route = entry["target"]["trip_route"]
            dates = [params["check_in_date"], params["check_out_date"]]
        if (route != [data.origin, data.destination]
                or dates != [str(data.departure_date), str(data.return_date)]
                or params["adults"] != data.travelers or params["currency"] != data.currency):
            raise HTTPException(422, "Trasa, daty, waluta i skład grupy muszą odpowiadać wybranej ofercie.")
        kinds.add(offer_category(kind))
        offers.append(entry)
    return offers


def versions(conn, trip_id: UUID):
    cursor = conn.execute(
        """SELECT version, created_at, plan, offers, choices FROM trip_plan_versions
           WHERE trip_id = %s ORDER BY version DESC""", (trip_id,)
    )
    rows = cursor.fetchall()
    if not rows:
        raise HTTPException(404, "Nie znaleziono zapisanej podróży.")
    return rows


def public_trip(trip_id: UUID, rows) -> SavedTrip:
    return SavedTrip(id=trip_id, versions=[
        TripVersion(version=number, created_at=created.isoformat(), plan=plan,
                    offers=[entry["quote"] for entry in offers])
        for number, created, plan, offers, _ in rows
    ])


def append_version(conn, trip_id, number, plan, offers, choices=()):
    conn.execute(
        """INSERT INTO trip_plan_versions (trip_id, version, plan, offers, choices)
           VALUES (%s, %s, %s, %s, %s)""", (trip_id, number, Jsonb(plan), Jsonb(offers), Jsonb(choices))
    )
    for entry in offers:
        quote = Quote.model_validate(entry["quote"])
        conn.execute(
            """INSERT INTO offer_snapshots
               (trip_id, provider, external_id, offer_type, price, currency, fetched_at, availability, summary)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (trip_id, quote.source, quote.id, quote.kind, quote.price, quote.currency,
             quote.fetched_at, quote.status, Jsonb({"version": number, "seller": quote.seller})),
        )


@router.post("", response_model=SavedTrip, status_code=201, dependencies=[Depends(require_json_write)])
async def save_trip(request: SaveTrip, account: SignedIn):
    requirements = TravelRequirements.model_validate(request.requirements.model_dump())
    if find_missing(requirements):
        raise HTTPException(422, "Uzupełnij dane podróży przed zapisem.")
    comparison = None
    choices = []
    if request.comparison_id:
        data = await search_store.get(f"comparison:{request.comparison_id}")
        if data is None:
            raise HTTPException(422, "Porównanie wygasło. Wygeneruj warianty ponownie.")
        if TravelRequirements.model_validate(data["requirements"]) != requirements:
            raise HTTPException(422, "Dane podróży się zmieniły. Wygeneruj warianty ponownie.")
        comparison = Comparison.model_validate(data["comparison"])
        choices = data["choices"]
        offers = variant_offers(comparison, request.selected_variant, choices)
        check_budget(comparison, request.selected_variant, requirements, request.accept_over_budget)
    else:
        if not request.plan:
            raise HTTPException(422, "Wygeneruj plan lub wybierz wariant przed zapisem.")
        offers = await resolve_offers(request.requirements)
    plan = PlanResponse(status="ready", requirements=requirements, plan=request.plan, comparison=comparison,
                        selected_variant=request.selected_variant if comparison else None).model_dump(mode="json")
    return await run_in_threadpool(store_trip, requirements, plan, offers, choices, account.id)


def check_budget(comparison, style, requirements, accepted):
    budget = next(v.budget for v in comparison.variants if v.id == style)
    if requirements.strict_budget and (budget.missing or budget.projected_remaining is None):
        raise HTTPException(422, "Brakuje wyceny części kosztów przy nieprzekraczalnym budżecie.")
    if budget.projected_remaining is not None and budget.projected_remaining < 0:
        if requirements.strict_budget:
            raise HTTPException(422, "Wariant przekracza nieprzekraczalny budżet.")
        if not accepted:
            raise HTTPException(422, "Potwierdź przekroczenie budżetu grupy.")


def variant_offers(comparison, variant_id, choices):
    variant = next((item for item in comparison.variants if item.id == variant_id), None)
    if variant is None:
        raise HTTPException(422, "Wybierz wariant podróży.")
    by_id = {entry["quote"]["id"]: entry for entry in choices}
    return [by_id[offer.id] for offer in variant.offers]


def store_trip(requirements, plan, offers, choices, user_id: UUID):
    try:
        with connect() as conn:
            owner = profile_id(conn, user_id)
            cursor = conn.execute(
                """INSERT INTO trips (origin, destination, start_date, end_date, budget, currency, travelers_count, user_id, profile_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (requirements.origin, requirements.destination, requirements.departure_date, requirements.return_date,
                 requirements.budget_amount, requirements.currency, requirements.travelers, user_id, owner),
            )
            (trip_id,) = cursor.fetchone()
            append_version(conn, trip_id, 1, plan, offers, choices)
            return public_trip(trip_id, versions(conn, trip_id))
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


@router.get("/{trip_id}", response_model=SavedTrip)
def open_trip(trip_id: UUID, account: SignedIn):
    try:
        with connect() as conn:
            require_trip_access(conn, trip_id, account.id)
            return public_trip(trip_id, versions(conn, trip_id))
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


def latest_version(trip_id: UUID, user_id: UUID):
    try:
        with connect() as conn:
            require_trip_access(conn, trip_id, user_id)
            return versions(conn, trip_id)[0]
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


def store_refresh(trip_id: UUID, current: int, plan: dict, refreshed: list[dict], choices: list[dict], user_id: UUID) -> SavedTrip:
    try:
        with connect() as conn:
            require_trip_access(conn, trip_id, user_id, lock=True)
            rows = versions(conn, trip_id)
            if rows[0][0] != current:
                raise HTTPException(409, "Podróż została już odświeżona. Otwórz najnowszą wersję.")
            append_version(conn, trip_id, current + 1, plan, refreshed, choices)
            return public_trip(trip_id, versions(conn, trip_id))
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


@router.post("/{trip_id}/refresh-program", response_model=SavedTrip, dependencies=[Depends(require_json_write)])
async def refresh_program(trip_id: UUID, request: RefreshTrip, account: SignedIn):
    current, _, plan, offers, choices = await run_in_threadpool(latest_version, trip_id, account.id)
    if current != request.version:
        raise HTTPException(409, "Otwórz najnowszą wersję podróży.")
    payload = PlanResponse.model_validate(plan)
    old_modes = (stop.transport.mode for variant in (payload.comparison.variants if payload.comparison else [])
                 for day in variant.days for stop in day.stops if stop.transport)
    choices = choices or offers
    payload.comparison = await compare(payload.requirements, [OfferSummary.model_validate(o["quote"]) for o in choices],
                                       next(old_modes, "walking"))
    payload.plan = None
    preferred = payload.selected_variant or "balanced"
    variant = next(v for v in payload.comparison.variants if v.id == preferred)
    payload.selected_variant = preferred if ((variant.budget.projected_remaining or 0) >= 0 and
        not (payload.requirements.strict_budget and variant.budget.missing)) else None
    offers = variant_offers(payload.comparison, preferred, choices) if payload.selected_variant else []
    return await run_in_threadpool(store_refresh, trip_id, current, payload.model_dump(mode="json"), offers, choices, account.id)


@router.post("/{trip_id}/refresh", response_model=SavedTrip, dependencies=[Depends(require_json_write)])
async def refresh_trip(trip_id: UUID, request: RefreshTrip, account: SignedIn):
    current, _, plan, offers, choices = await run_in_threadpool(latest_version, trip_id, account.id)
    if request.version != current:
        raise HTTPException(409, "Istnieje nowsza wersja podróży. Otwórz ją ponownie.")
    if not offers:
        raise HTTPException(422, "Ta podróż nie zawiera wybranej oferty.")
    refreshed = [await refresh_quote(entry) for entry in offers]
    if plan.get("comparison"):
        payload = PlanResponse.model_validate(plan)
        replacement = {old["quote"]["id"]: new for old, new in zip(offers, refreshed)}
        choices = [replacement.get(entry["quote"]["id"], entry) for entry in (choices or offers)]
        pairs = offer_pairs([OfferSummary.model_validate(entry["quote"]) for entry in choices])
        for variant in payload.comparison.variants:
            variant.offers = [
                OfferSummary.model_validate(replacement[offer.id]["quote"]) if offer.id in replacement else offer
                for offer in variant.offers
            ]
            ranked = rank_style(variant.id, pairs, payload.requirements, payload.comparison.destination,
                                variant.days, budget_for, pinned={o.id for o in variant.offers})
            variant.score, variant.criteria, variant.reasons = ranked.score, ranked.criteria, ranked.reasons
            variant.budget = ranked.budget
            flag = "Znane koszty przekraczają budżet."
            variant.issues = [message for message in variant.issues if message not in (flag, "Przewidywany koszt przekracza budżet grupy.")]
            if (variant.budget.projected_remaining or 0) < 0:
                variant.issues.insert(0, "Przewidywany koszt przekracza budżet grupy.")
            if variant.id == payload.selected_variant and ((variant.budget.projected_remaining or 0) < 0 or
                    (payload.requirements.strict_budget and variant.budget.missing)):
                payload.selected_variant = None
        plan = payload.model_dump(mode="json")
    return await run_in_threadpool(store_refresh, trip_id, current, plan, refreshed, choices, account.id)


@router.post("/{trip_id}/claim", response_model=SavedTrip, dependencies=[Depends(require_json_write)])
def claim_trip(trip_id: UUID, account: SignedIn):
    try:
        with connect() as conn:
            owner = profile_id(conn, account.id)
            claimed = conn.execute(
                """UPDATE trips SET profile_id = %s, user_id = %s
                   WHERE id = %s AND profile_id IS NULL AND (user_id IS NULL OR user_id = %s)
                   RETURNING id""", (owner, account.id, trip_id, account.id),
            ).fetchone()
            if claimed is None:
                require_trip_access(conn, trip_id, account.id, lock=True)
            return public_trip(trip_id, versions(conn, trip_id))
    except psycopg.Error as exc:
        raise storage_error(exc) from exc


@router.post("/{trip_id}/approve-variant", response_model=SavedTrip, dependencies=[Depends(require_json_write)])
def approve_variant(trip_id: UUID, request: ApproveVariant, account: SignedIn):
    try:
        with connect() as conn:
            require_trip_access(conn, trip_id, account.id, lock=True)
            rows = versions(conn, trip_id)
            current, _, raw_plan, _, choices = rows[0]
            if current != request.version:
                raise HTTPException(409, "Plan zmienił się. Otwórz aktualną wersję.")
            plan = PlanResponse.model_validate(raw_plan)
            if plan.comparison is None:
                raise HTTPException(422, "Ta wersja nie zawiera wariantów.")
            if plan.selected_variant == request.variant:
                return public_trip(trip_id, rows)
            offers = variant_offers(plan.comparison, request.variant, choices)
            check_budget(plan.comparison, request.variant, plan.requirements, request.accept_over_budget)
            plan.selected_variant = request.variant
            append_version(conn, trip_id, current + 1, plan.model_dump(mode="json"), offers, choices)
            return public_trip(trip_id, versions(conn, trip_id))
    except psycopg.Error as exc:
        raise storage_error(exc) from exc
