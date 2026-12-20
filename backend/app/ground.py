"""Dojazd samochodem i pociągiem: alternatywa dla wyszukiwania lotów.

Samochód: geokodowanie Open-Meteo + trasa OSRM, koszt to szacunek paliwa.
Pociąg: rozkład z SerpApi Google Maps Directions (tryb transportu publicznego).
Google nie podaje tam cen biletów, więc cena jest nieznana albo jest szacunkiem
wpisanym przez użytkownika. Nigdy nie udajemy ceny potwierdzonej przez przewoźnika.

Wyszukiwanie tworzy sesję w tym samym formacie co loty z dokładnymi datami,
dzięki czemu noclegi wyszukuje istniejący endpoint /api/flights/compare-hotels.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from . import search_store
from .flight_schemas import CalendarItem, CalendarResponse, Currency
from .flights import SESSION_TTL, get_session, save_session
from .offers import BookingLink, FlightSegment, Quote, entries, https_url
from .providers import local_data
from .providers.serpapi import SerpApiError, fetched_at, search_serpapi
from .tolls import CostLine, toll_report

router = APIRouter(prefix="/api/ground", tags=["Dojazd samochodem i pociągiem"])

SEATS_PER_CAR = 5
QUOTE_TTL = 1800
USER_AGENT = "TravelCrewAI/0.4 (academic trip planner)"


class GroundSearchRequest(BaseModel):
    mode: Literal["car", "train"]
    origin: str = Field(min_length=2, max_length=100, description="Miasto wyjazdu, np. Katowice")
    destination: str = Field(min_length=2, max_length=100, description="Miasto docelowe, np. Kraków")
    departure_date: date
    return_date: date
    adults: int = Field(default=2, ge=1, le=8)
    currency: Currency = "PLN"
    fuel_consumption: float = Field(default=7.0, gt=0, le=30, description="Spalanie w l/100 km")
    fuel_price: float | None = Field(default=None, gt=0, le=100, description="Cena litra paliwa w walucie podróży")

    @field_validator("origin", "destination")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Wpisz nazwę miasta")
        return value

    @model_validator(mode="after")
    def check(self):
        if self.origin.casefold() == self.destination.casefold():
            raise ValueError("Miejsce wyjazdu i cel podróży muszą się różnić")
        if self.departure_date < date.today() or self.return_date <= self.departure_date:
            raise ValueError("Wybierz przyszłe daty z powrotem po wyjeździe")
        if self.mode == "car" and self.fuel_price is None:
            raise ValueError("Podaj cenę litra paliwa, aby oszacować koszt przejazdu")
        return self


class TrainLeg(BaseModel):
    title: str
    operator: str | None = None
    origin: str
    destination: str
    departs: str
    arrives: str


class TrainOption(BaseModel):
    ref: str
    departs: str
    arrives: str
    duration_minutes: int | None = None
    changes: int
    legs: list[TrainLeg]
    operator_url: str | None = None


class GroundSearchResponse(BaseModel):
    session: CalendarResponse
    car: Quote | None = None
    outbound: list[TrainOption] = Field(default_factory=list)
    inbound: list[TrainOption] = Field(default_factory=list)
    note: str
    fetched_at: str


class TrainOfferRequest(BaseModel):
    search_id: str = Field(min_length=10, max_length=100)
    outbound_ref: str = Field(pattern=r"^[a-f0-9]{32}$")
    return_ref: str = Field(pattern=r"^[a-f0-9]{32}$")
    ticket_price_per_person: float | None = Field(
        default=None, gt=0, le=100000, allow_inf_nan=False,
        description="Szacowana cena biletów tam i z powrotem na osobę (opcjonalnie)",
    )


def journey_key(identity) -> str:
    return sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def target_for(kind: str, session: CalendarResponse) -> dict:
    """Dane potrzebne do sprawdzenia, czy oferta pasuje do trasy, dat i składu grupy planu."""
    term = session.items[0]
    return {
        "kind": kind,
        "params": {
            "departure_date": term.departure_date.isoformat(), "return_date": term.return_date.isoformat(),
            "adults": session.adults, "currency": session.currency,
        },
        "trip_route": [session.origin_iata, session.destination_iata],
    }


async def store_quote(quote: Quote, target: dict) -> None:
    await search_store.put(f"quote:{quote.id}", {"quote": quote.model_dump(mode="json"), "target": target}, QUOTE_TTL)


def fuel_cost(distance_km: float, consumption: float, price: float, travelers: int) -> float:
    """Paliwo za przejazd tam i z powrotem dla wszystkich samochodów grupy (bez opłat drogowych)."""
    cars = math.ceil(travelers / SEATS_PER_CAR)
    return round(2 * distance_km * consumption / 100 * price * cars, 2)


async def car_quote(request: GroundSearchRequest) -> tuple[Quote, str]:
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": USER_AGENT}) as client:
        try:
            start = await local_data.destination(client, request.origin)
            end = await local_data.destination(client, request.destination)
        except local_data.LocalDataError as exc:
            raise HTTPException(503, "Geokodowanie miast jest chwilowo niedostępne.") from exc
        if start is None or end is None:
            missing = request.origin if start is None else request.destination
            raise HTTPException(422, f"Nie rozpoznano miasta „{missing}”. Wpisz pełną nazwę miejscowości.")
        try:
            route = await local_data.driving_route(client, start, end)
        except local_data.LocalDataError as exc:
            raise HTTPException(503, "Wyznaczanie trasy samochodowej jest chwilowo niedostępne.") from exc
        if route is None:
            raise HTTPException(422, "Nie udało się wyznaczyć trasy samochodowej między tymi miastami.")
        cars = math.ceil(request.adults / SEATS_PER_CAR)
        # Zakładamy powrót tą samą trasą: te same kraje i odcinki płatne w obu kierunkach.
        tolls = await toll_report(client, route, request.departure_date, request.return_date, cars, request.currency)
    distance_km = round(float(route["distance"]) / 1000, 1)
    fuel = fuel_cost(distance_km, request.fuel_consumption, request.fuel_price, request.adults)
    recognized = " → ".join(", ".join(filter(None, (place.name, place.country))) for place in (start, end))
    breakdown = [CostLine(label=f"Paliwo ({2 * distance_km:g} km, {cars} {'auto' if cars == 1 else 'auta'})", amount=fuel,
                          note=f"{request.fuel_consumption:g} l/100 km, {request.fuel_price:g} {request.currency}/l"),
                 *tolls.lines]
    return Quote(
        id=uuid4().hex, kind="car", seller="Własny samochód",
        title=f"{request.origin} → {request.destination} samochodem" + (f" ({cars} auta)" if cars > 1 else ""),
        price=None,
        estimated_price=round(fuel + tolls.total, 2),
        cost_breakdown=breakdown, cost_warnings=tolls.warnings,
        currency=request.currency, fetched_at=datetime.now(timezone.utc).isoformat(),
        source="OSRM / OpenStreetMap · szacunek paliwa i winiet",
        duration_minutes=math.ceil(2 * float(route["duration"]) / 60), stops=0, distance_km=distance_km,
        travelers=request.adults,
        journey_key=journey_key(["car", request.origin.casefold(), request.destination.casefold()]),
    ), recognized


def departure_timestamp(day: date) -> int:
    # Poranny wyjazd; Google dopasowuje godzinę do strefy czasowej stacji początkowej.
    return int(datetime.combine(day, time(6, 0), tzinfo=timezone.utc).timestamp())


def clock(value) -> time | None:
    try:
        hours, minutes = str(value).strip()[:5].split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError):
        return None


def parse_trains(raw: dict, day: date) -> list[dict]:
    """Połączenia kolejowe z odpowiedzi Google Maps Directions (travel_mode=3).

    Godziny przychodzą jako HH:MM bez daty, dlatego kolejne godziny wcześniejsze
    od poprzednich oznaczają przejście przez północ.
    """
    options = []
    for direction in entries(raw, "directions"):
        if str(direction.get("travel_mode", "")).lower() != "transit":
            continue
        legs: list[TrainLeg] = []
        current, previous = day, None
        operator_url = None
        valid = True
        for trip in entries(direction, "trips"):
            start, end = trip.get("start_stop"), trip.get("end_stop")
            if not isinstance(start, dict) or not isinstance(end, dict):
                continue  # dojście pieszo między stacjami
            stamps = []
            for stop in (start, end):
                moment = clock(stop.get("time"))
                if moment is None or not stop.get("name"):
                    valid = False
                    break
                if previous is not None and moment < previous:
                    current += timedelta(days=1)
                previous = moment
                stamps.append(f"{current.isoformat()} {moment.strftime('%H:%M')}")
            if not valid:
                break
            service = trip.get("service_run_by") if isinstance(trip.get("service_run_by"), dict) else {}
            operator_url = operator_url or https_url(service.get("link"))
            legs.append(TrainLeg(title=str(trip.get("title") or "Pociąg"), operator=service.get("name"),
                                 origin=str(start["name"]), destination=str(end["name"]),
                                 departs=stamps[0], arrives=stamps[1]))
        if not valid or not legs:
            continue
        duration = direction.get("duration")
        options.append({
            "departs": legs[0].departs, "arrives": legs[-1].arrives,
            "duration_minutes": math.ceil(duration / 60) if isinstance(duration, (int, float)) and duration > 0 else None,
            "changes": len(legs) - 1, "legs": [leg.model_dump() for leg in legs], "operator_url": operator_url,
        })
    return options


async def train_options(request: GroundSearchRequest, search_id: str, direction: str) -> list[TrainOption]:
    outbound = direction == "outbound"
    day = request.departure_date if outbound else request.return_date
    params = {
        "engine": "google_maps_directions", "travel_mode": 3, "prefer": "train",
        "start_addr": request.origin if outbound else request.destination,
        "end_addr": request.destination if outbound else request.origin,
        "time": f"depart_at:{departure_timestamp(day)}", "hl": "pl", "gl": "pl",
    }
    try:
        raw = await search_serpapi(params)
    except SerpApiError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    result = []
    for option in parse_trains(raw, day)[:6]:
        ref = uuid4().hex
        await search_store.put(f"train:{ref}", {"search_id": search_id, "direction": direction, "option": option}, SESSION_TTL)
        result.append(TrainOption(ref=ref, **option))
    return result


@router.post("/search", response_model=GroundSearchResponse)
async def search_ground(request: GroundSearchRequest):
    session = CalendarResponse(
        search_id=uuid4().hex, origin_iata=request.origin, destination_iata=request.destination,
        month=request.departure_date.strftime("%Y-%m"), adults=request.adults, currency=request.currency,
        fetched_at=fetched_at({}), request_count=0, mode="exact", transport=request.mode,
        items=[CalendarItem(departure_date=request.departure_date, return_date=request.return_date,
                            nights=(request.return_date - request.departure_date).days)],
    )
    if request.mode == "car":
        quote, recognized = await car_quote(request)
        await store_quote(quote, target_for("car", session))
        await save_session(session)
        return GroundSearchResponse(
            session=session, car=quote, fetched_at=quote.fetched_at,
            note=(f"Trasa: {recognized}. Szacunek obejmuje paliwo tam i z powrotem"
                  + (" oraz winiety na trasie" if any(line.label.startswith("Winieta") for line in quote.cost_breakdown) else "")
                  + ". Zakładamy powrót tą samą drogą i brak jazdy po autostradach w czasie pobytu. "
                  "Nie obejmuje parkingów, opłat za tunele ani opłat od przejechanych kilometrów. "
                  "Czas przejazdu nie uwzględnia korków i postojów."),
        )
    await save_session(session)
    outbound = await train_options(request, session.search_id, "outbound")
    inbound = await train_options(request, session.search_id, "return")
    note = ("Rozkład z Google Maps przez SerpApi. Google nie podaje cen biletów: możesz wpisać szacowaną cenę, "
            "a przed podróżą sprawdź rozkład i kup bilet u przewoźnika.")
    if not outbound or not inbound:
        note = ("Nie znaleziono połączeń kolejowych w "
                + ("obu kierunkach" if not outbound and not inbound else "jednym z kierunków")
                + ". Sprawdź nazwy miast lub wybierz inny środek transportu. " + note)
    return GroundSearchResponse(session=session, outbound=outbound, inbound=inbound,
                                note=note, fetched_at=datetime.now(timezone.utc).isoformat())


async def stored_option(ref: str, search_id: str, direction: str) -> TrainOption:
    entry = await search_store.get(f"train:{ref}")
    if entry is None or entry["search_id"] != search_id or entry["direction"] != direction:
        raise HTTPException(422, "Wybrane połączenie wygasło. Wyszukaj pociągi ponownie.")
    return TrainOption(ref=ref, **entry["option"])


def segments(option: TrainOption) -> list[FlightSegment]:
    return [FlightSegment(number=leg.title, origin=leg.origin, destination=leg.destination,
                          departs=leg.departs, arrives=leg.arrives, airline=leg.operator or "Przewoźnik kolejowy")
            for leg in option.legs]


@router.post("/train-offer", response_model=Quote)
async def train_offer(request: TrainOfferRequest):
    session = await get_session(request.search_id)
    if session.transport != "train":
        raise HTTPException(422, "To wyszukiwanie nie dotyczy pociągów.")
    outbound = await stored_option(request.outbound_ref, request.search_id, "outbound")
    inbound = await stored_option(request.return_ref, request.search_id, "return")
    operators = list(dict.fromkeys(leg.operator for leg in outbound.legs + inbound.legs if leg.operator))
    durations = [option.duration_minutes for option in (outbound, inbound)]
    link = outbound.operator_url or inbound.operator_url
    quote = Quote(
        id=uuid4().hex, kind="train", seller=" / ".join(operators) or "Przewoźnik kolejowy",
        title=f"{session.origin_iata} ⇄ {session.destination_iata} pociągiem",
        price=None,
        estimated_price=(round(request.ticket_price_per_person * session.adults, 2)
                         if request.ticket_price_per_person is not None else None),
        currency=session.currency, fetched_at=datetime.now(timezone.utc).isoformat(),
        source="SerpApi Google Maps · rozkład bez cen biletów",
        outbound=segments(outbound), inbound=segments(inbound),
        duration_minutes=sum(durations) if all(d is not None for d in durations) else None,
        stops=outbound.changes + inbound.changes, travelers=session.adults,
        booking=BookingLink(url=link, label="Strona przewoźnika") if link else None,
        journey_key=journey_key(["train", [leg.model_dump() for leg in outbound.legs],
                                 [leg.model_dump() for leg in inbound.legs]]),
    )
    await store_quote(quote, target_for("train", session))
    return quote
