"""Kalendarz cen i szczegóły połączeń. Bez automatycznego spamowania płatnymi zapytaniami."""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from .flight_schemas import (
    CalendarItem, CalendarRequest, CalendarResponse, CompareHotelsRequest, ExactDatesRequest,
    DatesRequest, FlightDetailsResponse, FlightOption, HotelCandidate,
    HotelComparisonItem, HotelsComparisonResponse, ReturnRequest,
)
from . import search_store
from .offers import QuoteResult, entries, https_url, list_quotes, segment_key, total_rate
from .providers.serpapi import SerpApiError, fetched_at, search_serpapi

router = APIRouter(prefix="/api/flights", tags=["SerpApi: loty i kalendarz"])
SESSION_TTL = 1800


async def save_session(response: CalendarResponse) -> None:
    await search_store.put(f"session:{response.search_id}", response.model_dump(mode="json"), SESSION_TTL)


async def get_session(session_id: str) -> CalendarResponse:
    session = await search_store.get(f"session:{session_id}")
    if session is None:
        raise HTTPException(404, "Wyszukiwanie wygasło. Wyszukaj termin ponownie.")
    return CalendarResponse.model_validate(session)


def find_item(data: CalendarResponse, departure: date, returning: date) -> CalendarItem:
    for item in data.items:
        if item.departure_date == departure and item.return_date == returning:
            return item
    raise HTTPException(422, "Wybrany termin nie występuje w wynikach kalendarza.")


def parse_calendar(raw: dict, nights: int, first: date, last: date) -> list[CalendarItem]:
    output: list[CalendarItem] = []
    for entry in entries(raw, "prices"):
        if not isinstance(entry, dict):
            continue
        try:
            start = date.fromisoformat(entry["outbound_date"])
            end = date.fromisoformat(entry["return_date"])
            price = float(entry["price"])
        except (ValueError, TypeError, KeyError):
            continue
        if first <= start <= last and (end - start).days == nights and 0 < price < float("inf"):
            output.append(CalendarItem(
                departure_date=start, return_date=end, nights=nights,
                price=price, fetched_at=fetched_at(raw), low_price=bool(entry.get("low_price", False)),
            ))
    return output


def parse_options(raw: dict) -> list[FlightOption]:
    options: list[FlightOption] = []
    for entry in entries(raw, "best_flights") + entries(raw, "other_flights"):
        if not isinstance(entry, dict):
            continue
        legs = entries(entry, "flights")
        if not legs:
            continue
        first, last = legs[0], legs[-1]
        price = entry.get("price")
        try:
            price = float(price) if price is not None and 0 < float(price) < float("inf") else None
        except (ValueError, TypeError):
            price = None
        options.append(FlightOption(
            airline=" / ".join(dict.fromkeys(str(l.get("airline") or "?") for l in legs)),
            departure_time=(first.get("departure_airport") or {}).get("time"),
            arrival_time=(last.get("arrival_airport") or {}).get("time"),
            duration_minutes=entry.get("total_duration"),
            stops=max(0, len(legs) - 1),
            price=price,
            departure_token=entry.get("departure_token"),
            flight_numbers=[str(l["flight_number"]) for l in legs if l.get("flight_number")],
        ))
    return options


def rank_quality(options: list[FlightOption]) -> list[FlightOption]:
    """Ranking w obrębie pokazanych połączeń, bez udawania analizy całego miesiąca."""
    valid_prices = [o.price for o in options if o.price is not None]
    reference = min(valid_prices) if valid_prices else 1
    def score(o: FlightOption):
        # Brak danych o czasie/przesiadkach = brak premiowania.
        duration = o.duration_minutes if o.duration_minutes is not None else 9999
        stops = o.stops if o.stops is not None else 10
        price_factor = (o.price / reference) if o.price is not None else 10
        return duration + 90 * stops + 75 * price_factor
    return sorted(options, key=score)


@router.post("/calendar", response_model=CalendarResponse)
async def search_calendar(request: CalendarRequest):
    year, month = map(int, request.month.split("-"))
    last = date(year, month, calendar.monthrange(year, month)[1])
    first = max(date(year, month, 1), date.today() + timedelta(days=1))
    items: dict[tuple[date, date], CalendarItem] = {}
    timestamps = []
    partial = None
    for nights in range(request.min_nights, request.max_nights + 1):
        params = {
            "engine": "google_flights_calendar",
            "departure_id": request.origin_iata,
            "arrival_id": request.destination_iata,
            "date_range_start": first.isoformat(),
            "date_range_end": last.isoformat(),
            "round_trip_days": nights,
            "type": 1,
            "adults": request.adults,
            "currency": request.currency,
            "hl": "pl", "gl": "pl",
        }
        try:
            raw = await search_serpapi(params)
        except SerpApiError as exc:
            if timestamps and exc.status_code == 429:
                partial = "Częściowy kalendarz. " + str(exc)
                break
            raise HTTPException(exc.status_code, str(exc)) from exc
        timestamps.append(fetched_at(raw))
        for item in parse_calendar(raw, nights, first, last):
            key = (item.departure_date, item.return_date)
            if key not in items or item.price < items[key].price:
                items[key] = item
    response = CalendarResponse(
        search_id=uuid4().hex,
        origin_iata=request.origin_iata, destination_iata=request.destination_iata,
        month=request.month, adults=request.adults, currency=request.currency,
        fetched_at=min(timestamps), request_count=len(timestamps),
        min_nights=request.min_nights, max_nights=request.max_nights,
        items=sorted(items.values(), key=lambda x: (x.departure_date, x.price, x.nights)),
        warning=partial or ("Nie znaleziono terminów dla wybranej trasy i miesiąca. "
                 "Sprawdź lotniska lub długość pobytu." if not items else None),
    )
    await save_session(response)
    return response


def flight_params(s: CalendarResponse, departure: date, returning: date, token: str | None = None) -> dict:
    params = {
        "engine": "google_flights", "departure_id": s.origin_iata,
        "arrival_id": s.destination_iata,
        "outbound_date": departure.isoformat(), "return_date": returning.isoformat(),
        "type": 1, "adults": s.adults, "currency": s.currency,
        "hl": "pl", "gl": "pl",
    }
    if token:
        params["departure_token"] = token
    return params


@router.post("/details", response_model=FlightDetailsResponse)
async def flight_details(request: DatesRequest):
    s = await get_session(request.search_id)
    find_item(s, request.departure_date, request.return_date)
    try:
        raw = await search_serpapi(flight_params(s, request.departure_date, request.return_date))
    except SerpApiError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    details = FlightDetailsResponse(
        direction="outbound", currency=s.currency, date=request.departure_date,
        options=rank_quality(parse_options(raw))[:8], fetched_at=fetched_at(raw),
        note="Widoczne godziny dotyczą wylotu. Cena to oferta wyszukiwarki; wybór powrotu i bagażu może ją zmienić.",
    )
    await search_store.put(f"archive:outbound:{request.search_id}", {
        "dates": request.model_dump(mode="json"), "details": details.model_dump(mode="json"),
    }, SESSION_TTL)
    return details


@router.post("/exact", response_model=CalendarResponse)
async def exact_dates(request: ExactDatesRequest):
    session = CalendarResponse(
        search_id=uuid4().hex, origin_iata=request.origin_iata, destination_iata=request.destination_iata,
        month=request.departure_date.strftime("%Y-%m"), adults=request.adults, currency=request.currency,
        fetched_at=fetched_at({}), request_count=0, mode="exact",
        items=[CalendarItem(departure_date=request.departure_date, return_date=request.return_date,
                            nights=(request.return_date - request.departure_date).days)],
    )
    await save_session(session)
    return session


@router.post("/return-options", response_model=FlightDetailsResponse)
async def return_options(request: ReturnRequest):
    s = await get_session(request.search_id)
    find_item(s, request.departure_date, request.return_date)
    params = flight_params(s, request.departure_date, request.return_date)
    try:
        outbound_raw = await search_serpapi(params)
        outbound = next((row for row in entries(outbound_raw, "best_flights") + entries(outbound_raw, "other_flights")
                         if row.get("departure_token") == request.departure_token), None)
        if outbound is None:
            raise HTTPException(422, "Wylot wygasł. Pobierz ponownie połączenia.")
        raw = await search_serpapi({**params, "departure_token": request.departure_token})
    except SerpApiError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    options = []
    for row in entries(raw, "best_flights") + entries(raw, "other_flights"):
        parsed = parse_options({"best_flights": [row]})
        if not parsed:
            continue
        if row.get("booking_token"):
            ref = uuid4().hex
            await search_store.put(f"target:{ref}", {
                "kind": "flight", "params": params, "booking_token": row["booking_token"],
                "outbound": segment_key(outbound), "return": segment_key(row),
                "duration_minutes": (outbound["total_duration"] + row["total_duration"]
                                     if all(isinstance(leg.get("total_duration"), int) for leg in (outbound, row)) else None),
                "stops": max(0, len(entries(outbound, "flights")) - 1) + max(0, len(entries(row, "flights")) - 1),
            }, SESSION_TTL)
            parsed[0].offer_ref = ref
        options.extend(parsed)
    details = FlightDetailsResponse(
        direction="return", currency=s.currency, date=request.return_date,
        options=rank_quality(options)[:8], fetched_at=fetched_at(raw),
        note="Opcje rezerwacji zależą od wybranej pary lotów i aktualnej dostępności.",
    )
    if not request.for_comparison:
        await search_store.put(f"archive:returning:{request.search_id}", {
            "dates": request.model_dump(mode="json", exclude={"departure_token", "for_comparison"}), "details": details.model_dump(mode="json"),
        }, SESSION_TTL)
    return details


@router.get("/offers/{reference}", response_model=QuoteResult)
async def booking_options(reference: str):
    target = await search_store.get(f"target:{reference}")
    if target is None:
        raise HTTPException(404, "Oferta wygasła. Wyszukaj ją ponownie.")
    return await list_quotes(target)


hotel_price = total_rate


@router.post("/compare-hotels", response_model=HotelsComparisonResponse)
async def compare_hotels(request: CompareHotelsRequest):
    """Świadomie porównujemy tylko trzy NAJTAŃSZE terminy lotnicze: 3 dodatkowe zapytania."""
    s = await get_session(request.search_id)
    ranked = sorted(s.items, key=lambda x: (x.price is None, x.price or 0, x.departure_date))[:3]
    compared: list[HotelComparisonItem] = []
    timestamps = []
    for term in ranked:
        params = {
            "engine": "google_hotels", "q": f"hotels {request.city}",
            "check_in_date": term.departure_date.isoformat(),
            "check_out_date": term.return_date.isoformat(),
            "adults": s.adults, "currency": s.currency, "hl": "pl", "gl": "pl",
            "sort_by": 3,
        }
        try:
            raw = await search_serpapi(params)
            hotel_list = []
            timestamps.append(fetched_at(raw))
            for prop in entries(raw, "properties"):
                if not isinstance(prop, dict) or prop.get("type") not in ("hotel", None):
                    continue
                amount = hotel_price(prop)
                ref = None
                link = https_url(prop.get("link"))
                if prop.get("property_token"):
                    ref = uuid4().hex
                    await search_store.put(f"target:{ref}", {
                        "kind": "hotel", "params": {**params, "property_token": prop["property_token"]},
                        "property_url": link, "hotel_class": prop.get("extracted_hotel_class"),
                        "latitude": (prop.get("gps_coordinates") or {}).get("latitude"),
                        "longitude": (prop.get("gps_coordinates") or {}).get("longitude"),
                        "name": prop.get("name"),
                        "city": request.city, "rating": prop.get("overall_rating"),
                        "trip_route": [s.origin_iata, s.destination_iata],
                    }, SESSION_TTL)
                hotel_list.append(HotelCandidate(
                    name=str(prop.get("name") or "Hotel bez nazwy"),
                    price_total=amount,
                    rating=prop.get("overall_rating"),
                    url=link, offer_ref=ref, fetched_at=fetched_at(raw),
                ))
            hotel_list.sort(key=lambda h: (h.price_total is None, h.price_total or 0))
            cheapest = hotel_list[0] if hotel_list else None
            alternatives = hotel_list[1:3]
            if len(hotel_list) > 3:
                rated = [hotel for hotel in hotel_list[2:] if hotel.offer_ref and hotel.rating is not None]
                if rated:
                    alternatives[1] = max(rated, key=lambda hotel: hotel.rating)
            compared.append(HotelComparisonItem(
                departure_date=term.departure_date, return_date=term.return_date,
                nights=term.nights, calendar_flight_price=term.price,
                hotel=cheapest, alternatives=alternatives,
                indicative_total=round(term.price + cheapest.price_total, 2) if cheapest and cheapest.price_total is not None and term.price is not None else None,
                error=None if cheapest else "SerpApi nie zwróciło hoteli dla tego miasta i terminu.",
            ))
        except SerpApiError as exc:
            # Błąd limitu lub autoryzacji powinien być widoczny, nie traktowany jako brak hotelu.
            if s.mode == 'exact' or exc.status_code in (429, 503):
                raise HTTPException(exc.status_code, str(exc)) from exc
            compared.append(HotelComparisonItem(
                departure_date=term.departure_date, return_date=term.return_date,
                nights=term.nights, calendar_flight_price=term.price,
                error="Nie udało się pobrać cen hotelowych dla tego terminu.",
            ))
    details = HotelsComparisonResponse(
        currency=s.currency, fetched_at=min(timestamps) if timestamps else fetched_at({}), compared=compared,
        note=("Sprawdź cenę i dostępność noclegu w szczegółach oferty." if s.mode == "exact" else
              "Porównano tylko 3 najtańsze terminy według lotów, nie cały miesiąc. "
              "Suma = orientacyjna cena z kalendarza lotów + najtańszy znaleziony hotel "
              "dla podanych dat i liczby dorosłych. Nie obejmuje jedzenia, transportu, "
              "atrakcji ani ewentualnych dopłat. Nie jest to potwierdzona oferta rezerwacyjna."),
    )
    await search_store.put(f"archive:hotels:{request.search_id}", details.model_dump(mode="json"), SESSION_TTL)
    return details
