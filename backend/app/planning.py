"""Deterministic Budget, Optimizer, Planner and Critic nodes for a trip comparison."""
import asyncio
import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from .ranking import offer_pairs, rank_style
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from .planning_models import Budget, Comparison, Day, Destination, Forecast, Leg, LocalEvent, OfferSummary, Place, Stop, Style, Variant
from .providers import discovery, local_data, local_fallbacks
from .providers.serpapi import extra_search_enabled, usage
from .schedule import allows_visit, timed_event, minutes
from .schemas import TravelRequirements

STYLES: tuple[Style, ...] = ("economic", "balanced", "comfort")
INTERESTS = {
    "restaurant": ("jedzen", "kulin", "kuchni", "restaur"), "cafe": ("kaw", "deser"),
    "museum": ("muze", "histori", "sztuk"), "gallery": ("sztuk", "galer"),
    "castle": ("architektur", "histori", "zamek"), "park": ("przyrod", "park", "spacer"),
    "monument": ("architektur", "histori", "zabyt"), "viewpoint": ("widok", "fotograf", "natura"),
}


class ComparisonState(TypedDict, total=False):
    requirements: TravelRequirements
    offers: list[OfferSummary]
    mobile_mode: str
    destination: Destination | None
    places: list[Place]
    attractions: list[Place]
    food: list[Place]
    events: list[LocalEvent]
    forecasts: list[Forecast]
    variants: list[Variant]
    notices: list[str]


async def provider_or_default(operation, default):
    try:
        return await operation, True
    except (local_data.LocalDataError, ValidationError, KeyError, TypeError):
        return default, False


async def local_context(state: ComparisonState) -> dict:
    requirements = state["requirements"]
    async with httpx.AsyncClient(timeout=13, headers={"User-Agent": "TravelCrewAI/0.4 (academic trip planner)"}) as client:
        target = requirements.destination_city or requirements.destination
        airport = local_data.AIRPORT_CITIES.get(requirements.destination)
        if airport and target.casefold() == airport[0].casefold():
            target = requirements.destination
        center, reached = await provider_or_default(local_data.destination(client, target), None)
        if center is None and target.strip().casefold() in {"fco", "cia", "rzym", "rome", "roma"}:
            center = local_fallbacks.ROME
        if center is None:
            message = ("Nie rozpoznano miasta docelowego. Wpisz nazwę miasta lub znany kod IATA."
                       if reached else "Geokodowanie miejsca docelowego jest chwilowo niedostępne.")
            return {"destination": None, "places": [], "forecasts": [], "notices": [message]}
        (points, points_ok), (forecasts, forecast_ok), (events, events_ok) = await asyncio.gather(
            provider_or_default(local_data.places(client, center), []),
            provider_or_default(local_data.weather(client, center, requirements.departure_date, requirements.return_date), []),
            provider_or_default(local_data.events(client, center, requirements.departure_date, requirements.return_date), []),
        )
        async def supplements():
            if events:
                return events, True
            found, extra_ok = await provider_or_default(local_fallbacks.extra_events(
                client, center, requirements.departure_date, requirements.return_date), [])
            if found or not extra_search_enabled():
                return found, extra_ok or events_ok
            try:
                listed = await discovery.events(center, requirements.departure_date, requirements.return_date)
            except (TimeoutError, discovery.SerpApiError):
                listed = []
            if listed:
                return listed, True
            try:
                return await discovery.indexed_events(client, center, requirements.departure_date, requirements.return_date), True
            except (TimeoutError, discovery.SerpApiError):
                return [], False

        async def climate():
            if forecasts:
                return ""
            note, _ = await provider_or_default(local_fallbacks.climate_note(
                client, center, requirements.departure_date, requirements.return_date), "")
            return note

        points, (events, events_reached), climate_summary = await asyncio.gather(
            local_fallbacks.fill_places(center, points), supplements(), climate())
    notices = []
    if usage.get() and usage.get().limited:
        notices.append("Osiągnięto limit SerpApi. Plan obejmuje dotychczas pobrane dane.")
    if not events:
        notices.append("Brak potwierdzonych wydarzeń w sprawdzonych katalogach dla tego terminu." if events_reached else "Część źródeł wydarzeń nie odpowiedziała. Spróbuj odświeżyć program później.")
    if not forecasts:
        notices.append(climate_summary or "Prognoza dzienna jest niedostępna dla tego terminu.")
    return {"destination": center, "events": events, "places": points, "forecasts": forecasts, "notices": notices}


def budget_for(chosen, requirements, days=()):
    from .planning_models import CostCategory
    from .offers import offer_category
    names = {"transport":"dojazd", "hotel":"nocleg", "local":"transport lokalny", "tickets":"atrakcje",
             "food":"wyżywienie", "other":"pozostałe wydatki"}
    amounts = {}
    offer_estimates = {}
    unknown = set(names)
    for offer in chosen:
        if offer.currency != requirements.currency:
            continue
        category = offer_category(offer.kind)
        if offer.price is not None:
            amounts[category] = Decimal(str(offer.price))
            unknown.discard(category)
        elif offer.estimated_price is not None:
            # Np. paliwo albo bilet kolejowy wpisany przez użytkownika: szacunek, nie cena sprzedawcy.
            offer_estimates[category] = Decimal(str(offer.estimated_price))
            unknown.discard(category)
    travelers = requirements.travelers or 1
    ticket_complete = True
    has_ticket = False
    passes = {}
    for day in days:
        visits = [(stop.place.admission, stop.place.free, stop.time) for stop in day.stops if stop.place.kind == "attraction"]
        if day.event:
            visits.append((day.event.admission, False, day.event.starts_at[11:16]))
        for fare, free, clock in visits:
            has_ticket = True
            if free is True and not (fare and fare.amount_per_person):
                amounts.setdefault("tickets", Decimal(0))
                continue
            if not fare or fare.amount_per_person is None or fare.currency != requirements.currency:
                ticket_complete = False
                continue
            if fare.pass_id:
                minute = day.date.toordinal()*1440 + minutes(clock)
                if minute < passes.get(fare.pass_id, 0):
                    continue
                passes[fare.pass_id] = minute + 1440
            amounts["tickets"] = amounts.get("tickets", Decimal(0)) + Decimal(str(fare.amount_per_person))*travelers
    if has_ticket and ticket_complete:
        unknown.discard("tickets")
    estimates = {k:v*travelers for k,v in requirements.estimates_per_person.items()}
    estimates.update(offer_estimates)
    known = sum(amounts.values(), Decimal(0))
    estimated = sum(estimates.values(), Decimal(0))
    limit = Decimal(str(requirements.budget_amount))
    return Budget(currency=requirements.currency, limit=float(limit), known_total=float(known),
                  estimated_total=float(estimated), projected_total=float(known+estimated) if amounts or estimates else None,
                  remaining=float(limit-known), missing=[names[k] for k in names if k in unknown and k not in estimates],
                  categories=[CostCategory(name=label, verified=amounts.get(k), estimated=estimates.get(k),
                                           unknown=k in unknown and k not in estimates) for k,label in names.items()])


def prepare_programs(state: ComparisonState) -> dict:
    return {"variants": [Variant(id=style, offers=[], budget=budget_for([], state["requirements"])) for style in STYLES]}


def optimize(state: ComparisonState) -> dict:
    pairs = offer_pairs(state["offers"])
    days = {v.id: v.days for v in state.get("variants", [])}
    variants = [rank_style(style, pairs, state["requirements"], state.get("destination"),
                           days.get(style, []), budget_for) for style in STYLES]
    notices = list(state.get("notices", []))
    identities = {(f.journey_key or f.id if f else None, h.journey_key or h.id if h else None) for f,h in pairs}
    if len(identities) == 1:
        notices.append("Ograniczona pula ofert. Dostępna jest najwyżej jedna kombinacja dojazdu i hotelu.")
    elif len({tuple(o.journey_key or o.id for o in v.offers) for v in variants}) < len(variants):
        notices.append("Część wariantów wybrała ten sam dojazd i hotel spośród dostępnych ofert.")
    return {"variants": variants, "notices": notices}


def distance(first: Place | Destination, second: Place | Destination) -> float:
    """Short-distance approximation used only for ranking, never as a routed leg."""
    latitude = math.radians((first.lat + second.lat) / 2)
    return math.hypot(first.lat - second.lat, (first.lon - second.lon) * math.cos(latitude))


def choose_place(candidates: list[Place], near: Place | Destination, interests: str, style: Style, rain: bool):
    def rank(place: Place):
        match = any(word in interests for word in INTERESTS.get(place.category, ()))
        local_food = (any(word in interests for word in ("lokaln", "regionaln", "kuchni"))
                      and place.cuisine is not None and "regional" in place.cuisine)
        return (int(rain and not place.indoor), int(style == "economic" and place.free is not True),
                int(not (match or local_food)), distance(place, near), not useful_details(place), place.id)
    return min(candidates, key=rank) if candidates else None


def useful_details(place):
    return bool(place.admission or place.free is True) if place.kind == "attraction" else bool(place.cuisine or place.website or place.price_level)


def rank_places(state: ComparisonState, kind: str) -> list[Place]:
    center = state["destination"]
    if not center:
        return []
    interests = " ".join(state["requirements"].interests).casefold()
    def priority(place: Place):
        keywords = (*INTERESTS.get(place.category, ()), *(place.cuisine or "").casefold().split(";"))
        matches = any(word and word in interests for word in keywords)
        return (not matches, not useful_details(place), -(place.rating or 0) if (place.reviews or 0) >= 10 else 0,
                distance(center, place), place.name)
    return sorted((p for p in state["places"] if p.kind == kind), key=priority)


def attractions_agent(state: ComparisonState) -> dict:
    return {"attractions": rank_places(state, "attraction")}


def food_agent(state: ComparisonState) -> dict:
    return {"food": rank_places(state, "food")}


def build_days(state: ComparisonState) -> dict:
    req = state["requirements"]
    center = state["destination"]
    span = (req.return_date - req.departure_date).days
    forecasts = {item.date: item for item in state["forecasts"]}
    interests = " ".join(req.interests).casefold()
    culinary = any(word in interests for word in ("jedzen", "kulin", "kuchni", "restaur"))
    nightlife = any(word in interests for word in ("sylwest", "zabaw", "imprez", "nocne życie"))
    notices = list(state["notices"])
    if span > 14:
        notices.append("Szczegółowy harmonogram obejmuje pierwsze 14 dni pobytu i dzień powrotu.")
    offsets = list(range(min(span, 14))) + [span]
    variants = []
    for variant in state["variants"]:
        unused = [*state["attractions"], *state["food"]]
        days = []
        for offset in offsets:
            day = req.departure_date + timedelta(days=offset)
            forecast = forecasts.get(day)
            rain = bool(forecast and (forecast.precipitation or 0) >= 60)
            note = None
            stops = []
            event, event_minute = timed_event(state.get("events", []), day)
            if offset == 0 or offset == span:
                note = "Przyjazd i czas na transfer." if offset == 0 else "Wyjazd i czas na transfer."
            elif center:
                slots = {
                    "economic": [("10:00", "attraction"), ("13:00", "food"), ("15:30", "attraction")],
                    "balanced": [("10:00", "attraction"), ("13:00", "food"), ("15:30", "attraction")],
                    "comfort": [("10:30", "attraction"), ("13:30", "food")],
                }[variant.id]
                if culinary:
                    slots = [*slots, ("19:00", "food")]
                near = center
                for time, kind in slots:
                    duration = 60 if kind == "food" else 90
                    if event_minute is not None and minutes(time) + duration + 30 > event_minute:
                        continue
                    nearby = [place for place in unused if place.kind == kind
                              and allows_visit(place.opening_hours, day, time, duration) is not False]
                    place = choose_place(nearby, near, interests, variant.id, rain)
                    if place:
                        stops.append(Stop(time=time, place=place, visit_minutes=duration,
                                          reason=("Pasuje do podanych zainteresowań." if any(
                                              word in interests for word in INTERESTS.get(place.category, ()))
                                              else "Bezpłatny wstęp w wariancie ekonomicznym." if variant.id == "economic" and place.free
                                              else "Miejsce pod dachem przy spodziewanym deszczu." if rain and place.indoor
                                              else "Punkt dobrany do lokalizacji i wolnego czasu w programie."),
                                          hours_verified=allows_visit(place.opening_hours, day, time, duration) is True))
                        unused.remove(place)
                        near = place
            if not stops and note is None:
                theme = req.interests[(offset - 1) % len(req.interests)] if req.interests else "zwiedzanie miasta"
                note = f"Propozycja na dzień: spacer i czas na {theme}. Konkretne miejsca wymagają sprawdzenia."
            if nightlife and (day.month, day.day) == (12, 31) and offset != span:
                evening = "Wieczorem: kolacja sylwestrowa i wyjście na zabawę. Sprawdź program i rezerwacje na ten termin."
                note = " ".join(filter(None, [note, evening]))
            days.append(Day(date=day, stops=stops, event=event, weather=forecast, note=note))
        variants.append(variant.model_copy(update={"days": days}))
    return {"variants": variants, "notices": notices}


async def transport(state: ComparisonState) -> dict:
    memo: dict[tuple[str, str], Leg | None] = {}
    attempts = 0
    deadline = asyncio.get_running_loop().time() + 6
    mode = state.get("mobile_mode", "walking")
    notices: list[str] = []
    async with httpx.AsyncClient(timeout=5, headers={"User-Agent": "TravelCrewAI/0.4 (academic trip planner)"}) as client:
        for variant in state["variants"]:
            for day in variant.days:
                kept = day.stops[:1]
                for second in day.stops[1:]:
                    first = kept[-1]
                    key = (first.place.id, second.place.id)
                    remaining = deadline - asyncio.get_running_loop().time()
                    if key not in memo and attempts < 6 and remaining > 0:
                        # Cap requests across the entire comparison, including duplicate legs.
                        attempts += 1
                        try:
                            async with asyncio.timeout(remaining):
                                memo[key], _ = await provider_or_default(local_data.route(client, first.place, second.place, mode), None)
                        except TimeoutError:
                            memo[key] = None
                    leg = memo.get(key)
                    transfer = math.ceil(leg.duration_seconds / 60) if leg else 0
                    if minutes(first.time) + first.visit_minutes + transfer <= minutes(second.time):
                        second.transport = leg
                        kept.append(second)
                day.stops = kept
    if attempts and any(stop.transport is None for var in state["variants"] for day in var.days for stop in day.stops[1:]):
        notices.append("Część odcinków nie ma potwierdzonej trasy lub czasu przejazdu.")
    return {"variants": state["variants"], "notices": [*state["notices"], *notices]}


def critic(state: ComparisonState) -> dict:
    req = state["requirements"]
    variants = []
    for variant in state["variants"]:
        variant.budget = budget_for(variant.offers, req, variant.days)
        issues = ["Przewidywany koszt przekracza budżet grupy."] if (variant.budget.projected_remaining or 0) < 0 else []
        seen = set()
        for day in variant.days:
            if not req.departure_date <= day.date <= req.return_date:
                issues.append("Dzień wypada poza datami podróży.")
            previous = None
            for stop in day.stops:
                if stop.place.id in seen:
                    issues.append("Harmonogram powtarza ten sam punkt.")
                seen.add(stop.place.id)
                visit = 60 if previous and previous.place.kind == "food" else 90
                transfer = math.ceil(stop.transport.duration_seconds / 60) if stop.transport else 0
                if previous and minutes(stop.time) - minutes(previous.time) < visit + transfer:
                    issues.append(f"{day.date} Dojazd lub wizyta mogą kolidować z punktem o {stop.time}.")
                previous = stop
        if seen:
            issues.append("Przed wizytą sprawdź godziny otwarcia i bilety.")
        if req.constraints:
            issues.append("Ograniczenia opisane we własnych słowach wymagają potwierdzenia przez podróżnika.")
        variants.append(variant.model_copy(update={"issues": list(dict.fromkeys(issues))}))
    return {"variants": variants}


builder = StateGraph(ComparisonState)
for name, node in (("local_context", local_context), ("optimizer_budget", optimize), ("prepare_programs", prepare_programs),
                   ("attractions_agent", attractions_agent), ("food_agent", food_agent), ("planner", build_days), ("transport", transport), ("critic", critic)):
    builder.add_node(name, node)
for previous, following in zip(
    [START, "local_context", "prepare_programs", "attractions_agent", "food_agent", "planner", "transport", "optimizer_budget", "critic"],
    ["local_context", "prepare_programs", "attractions_agent", "food_agent", "planner", "transport", "optimizer_budget", "critic", END],
):
    builder.add_edge(previous, following)
comparison_graph = builder.compile()


async def compare(requirements: TravelRequirements, offers: list[OfferSummary], mode: str) -> Comparison:
    state = await comparison_graph.ainvoke({"requirements": requirements, "offers": offers, "mobile_mode": mode})
    suggestions = state["attractions"][:6]
    for place in state["attractions"][6:]:
        if place.admission and len(suggestions) < 8:
            suggestions.append(place)
    return Comparison(attractions=suggestions, food=state["food"][:6], events=state.get("events", []),
                      destination=state["destination"], variants=state["variants"], notices=state["notices"],
                      fetched_at=datetime.now(timezone.utc).isoformat())

