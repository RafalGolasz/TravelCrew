"""Normalized provider quotes and the information needed to refresh them."""
import re
import json
from hashlib import sha256
from datetime import date
from typing import Literal
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import search_store
from .tolls import CostLine
from .providers.serpapi import SerpApiError, fetched_at, search_serpapi


class BookingLink(BaseModel):
    url: str
    fields: list[tuple[str, str]] | None = None
    label: str = "Otwórz ofertę"


class FlightSegment(BaseModel):
    number: str
    origin: str
    destination: str
    departs: str
    arrives: str
    airline: str


TransportKind = Literal["flight", "car", "train"]
TRANSPORT_KINDS: tuple[str, ...] = ("flight", "car", "train")
GROUND_KINDS: tuple[str, ...] = ("car", "train")


def offer_category(kind: str) -> str:
    """Dojazd (lot, pociąg, samochód) albo nocleg: plan zawiera najwyżej jedną ofertę każdej kategorii."""
    return "transport" if kind in TRANSPORT_KINDS else kind


class Quote(BaseModel):
    journey_key: str | None = None
    outbound: list[FlightSegment] = Field(default_factory=list)
    inbound: list[FlightSegment] = Field(default_factory=list)
    travelers: int | None = None
    check_in: date | None = None
    check_out: date | None = None
    nights: int | None = None
    hotel_class: int | None = None
    latitude: float | None = None
    longitude: float | None = None
    address: str | None = None
    room: str | None = None
    id: str
    kind: Literal["flight", "hotel", "car", "train"]
    seller: str
    title: str | None = None
    price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    currency: str
    fetched_at: str
    source: str
    booking: BookingLink | None = None
    property_url: str | None = None
    leg_links: list[BookingLink] = Field(default_factory=list)
    separate_tickets: bool = False
    product_key: str | None = None
    city: str | None = None
    duration_minutes: int | None = None
    stops: int | None = None
    rating: float | None = None
    status: Literal["available", "unconfirmed"] = "available"
    # Szacunek kosztu dla całej grupy (np. paliwo, cena biletu podana przez użytkownika).
    # Nigdy nie jest traktowany jako cena potwierdzona przez sprzedawcę.
    estimated_price: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    distance_km: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    # Składniki szacunku (np. paliwo, winiety) i ostrzeżenia o kosztach, których nie wyceniamy.
    cost_breakdown: list[CostLine] = Field(default_factory=list)
    cost_warnings: list[str] = Field(default_factory=list)


class QuoteResult(BaseModel):
    offers: list[Quote]
    fetched_at: str


def https_url(value) -> str | None:
    if not isinstance(value, str) or any(char.isspace() or char == "\\" for char in value):
        return None
    try:
        url = urlsplit(value)
        return value if url.scheme == "https" and url.hostname and not url.username else None
    except ValueError:
        return None


def amount(value) -> float | None:
    return value if type(value) in (int, float) and 0 < value < float("inf") else None


def total_rate(data: dict) -> float | None:
    rates = data.get("total_rate") or {}
    return next((price for key in ("extracted_after_taxes_fees", "extracted_lowest", "extracted_display_price")
                 if (price := amount(rates.get(key))) is not None), None)


def entries(data: dict, key: str) -> list[dict]:
    values = data.get(key)
    return [value for value in values if isinstance(value, dict)] if isinstance(values, list) else []


async def provider(params: dict) -> dict:
    try:
        return await search_serpapi(params)
    except SerpApiError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def segment_key(flight: dict) -> list[list[str]]:
    return [
        [str(leg.get("flight_number") or ""), str((leg.get("departure_airport") or {}).get("id") or ""),
         str((leg.get("arrival_airport") or {}).get("id") or ""),
         str((leg.get("departure_airport") or {}).get("time") or ""),
         str((leg.get("arrival_airport") or {}).get("time") or ""), str(leg.get("airline") or ""),
         str(leg.get("travel_class") or "")]
        for leg in entries(flight, "flights")
    ]


def matching_flight(raw: dict, key: list[list[str]]) -> dict:
    if not key or any(len(leg) < 6 or not all(leg[:6]) for leg in key):
        return {}
    matches = [f for f in entries(raw, "best_flights") + entries(raw, "other_flights") if segment_key(f) == key]
    return matches[0] if len(matches) == 1 else {}


def product_key(target, option):
    params = target["params"]
    if target["kind"] == "hotel":
        fields = ("room_id", "rate_id", "room_type", "room_name", "room", "board", "meal_plan", "breakfast",
                  "free_cancellation", "cancellation_policy", "refundable", "num_guests")
        attributes = {k: option[k] for k in fields if k in option}
        if not (attributes.get("rate_id") or
                (any(attributes.get(k) for k in ("room_id","room_type","room_name","room"))
                 and any(k in attributes for k in ("board","breakfast","meal_plan"))
                 and any(k in attributes for k in ("free_cancellation","cancellation_policy","refundable")))):
            return None
        scope = [params.get(k) for k in ("property_token","check_in_date","check_out_date","adults","currency")]
        if not all(scope):
            return None
    else:
        scope = [target["outbound"], target["return"], params.get("adults"), params.get("currency")]
        attributes = {k: option[k] for k in ("fare_id","fare_name","booking_class","travel_class","baggage_prices") if k in option}
    return sha256(json.dumps([scope, attributes], sort_keys=True).encode()).hexdigest()


def booking_link(details: dict, label: str = "Otwórz ofertę") -> BookingLink | None:
    request = details.get("booking_request")
    if not isinstance(request, dict):
        return None
    url = https_url(request.get("url"))
    if url is None:
        return None
    post = request.get("post_data")
    if post is None:
        return BookingLink(url=url, label=label)
    fields = parse_qsl(post, keep_blank_values=True) if isinstance(post, str) else []
    if not fields or not re.fullmatch(r"https://www\.google\.com/travel/clk/f(?:\?[^#]*)?", url):
        return None
    return BookingLink(url=url, fields=fields, label=label)


def segments(rows):
    return [FlightSegment(number=row[0], origin=row[1], destination=row[2], departs=row[3],
                          arrives=row[4], airline=row[5]) for row in rows if len(row) >= 6]


def journey_key(identity):
    return sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


async def list_quotes(target: dict, *, refresh: bool = False) -> QuoteResult:
    params = dict(target["params"])
    if refresh:
        params["no_cache"] = True
    if target["kind"] == "flight":
        token = target["booking_token"]
        if refresh:
            outbound = matching_flight(await provider(params), target["outbound"])
            departure_token = outbound.get("departure_token")
            token = None
            if departure_token:
                returning = matching_flight(await provider({**params, "departure_token": departure_token}), target["return"])
                token = returning.get("booking_token")
        if not token:
            return QuoteResult(offers=[], fetched_at=fetched_at({}))
        raw = await provider({**params, "booking_token": token})
        quotes = []
        for option in entries(raw, "booking_options"):
            together = option.get("together")
            if not isinstance(together, dict) or not together.get("book_with"):
                continue
            separate = option.get("separate_tickets") is True
            legs = []
            if separate:
                for key, label in (("departing", "Otwórz ofertę wylotu"), ("returning", "Otwórz ofertę powrotu")):
                    details = option.get(key)
                    link = booking_link(details, label) if isinstance(details, dict) else None
                    if link:
                        legs.append(link)
            quotes.append(Quote(
                id=uuid4().hex, kind="flight", product_key=product_key(target, together), seller=together["book_with"],
                title=" / ".join(" + ".join(segment[0] for segment in target[leg]) for leg in ("outbound", "return")),
                price=amount(together.get("price")), travelers=params.get("adults"),
                outbound=segments(target["outbound"]), inbound=segments(target["return"]),
                journey_key=journey_key([target["outbound"], target["return"]]),
                currency=params["currency"], fetched_at=fetched_at(raw), source="SerpApi Google Flights",
                booking=booking_link(together), separate_tickets=separate, leg_links=legs,
                duration_minutes=target.get("duration_minutes"), stops=target.get("stops"),
            ))
    else:
        raw = await provider(params)
        quotes = []
        start = date.fromisoformat(params["check_in_date"]) if params.get("check_in_date") else None
        end = date.fromisoformat(params["check_out_date"]) if params.get("check_out_date") else None
        for price in entries(raw, "prices"):
            if not price.get("source") or price.get("num_guests", params["adults"]) != params["adults"]:
                continue
            url = https_url(price.get("link"))
            quotes.append(Quote(
                id=uuid4().hex, kind="hotel", product_key=product_key(target, price), seller=price["source"], title=target.get("name"), price=total_rate(price),
                currency=params["currency"], fetched_at=fetched_at(raw), source="SerpApi Google Hotels",
                booking=BookingLink(url=url) if url else None, property_url=target.get("property_url"),
                city=target.get("city"), rating=target.get("rating"), travelers=params.get("adults"),
                check_in=start, check_out=end,
                nights=(end-start).days if start and end else None,
                journey_key=journey_key(params["property_token"]) if params.get("property_token") else None,
                hotel_class=target.get("hotel_class"), address=raw.get("address"),
                latitude=target.get("latitude"), longitude=target.get("longitude"),
                room=next((price[k] for k in ("room_name", "room_type", "room") if isinstance(price.get(k), str)), None),
            ))
    identities = [(q.seller, q.product_key, q.separate_tickets) for q in quotes]
    for q in quotes:
        if identities.count((q.seller, q.product_key, q.separate_tickets)) > 1:
            q.product_key = None
    if not refresh:
        for quote in quotes:
            await search_store.put(f"quote:{quote.id}", {"quote": quote.model_dump(mode="json"), "target": target}, 1800)
    return QuoteResult(offers=quotes, fetched_at=fetched_at(raw))


async def refresh_quote(entry: dict) -> dict:
    previous = Quote.model_validate(entry["quote"])
    params = entry["target"]["params"]
    if previous.kind in GROUND_KINDS:
        # Trasa i rozkład nie mają ceny sprzedawcy do odświeżenia; szacunek pozostaje bez zmian.
        if date.fromisoformat(params["departure_date"]) < date.today():
            raise HTTPException(422, "Termin zapisanej oferty już minął.")
        return entry
    date_key = "outbound_date" if previous.kind == "flight" else "check_in_date"
    if date.fromisoformat(params[date_key]) < date.today():
        raise HTTPException(422, "Termin zapisanej oferty już minął.")
    result = await list_quotes(entry["target"], refresh=True)
    same_seller = [quote for quote in result.offers if quote.seller == previous.seller and quote.separate_tickets == previous.separate_tickets
                   and previous.product_key and previous.product_key == quote.product_key and quote.currency == previous.currency]
    if len(same_seller) == 1 and same_seller[0].price is not None:
        quote = same_seller[0]
    else:
        quote = previous.model_copy(update={
            "id": uuid4().hex, "price": None, "booking": None, "leg_links": [], "status": "unconfirmed",
            "fetched_at": result.fetched_at,
        })
    return {**entry, "quote": quote.model_dump(mode="json")}

