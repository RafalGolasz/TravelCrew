"""Deterministic offer scoring. Price/duration/distance are relative to the eligible pool."""
import math
import os
from datetime import datetime
from itertools import product

from .offers import TRANSPORT_KINDS
from .planning_models import Variant

# Weights express priorities, not surcharges. Missing measurements cannot earn points.
WEIGHTS = {
    "economic": dict(price=78, duration=4, stops=4, hours=2, location=2, rating=2,
                     standard=1, local=4, interests=2, feasibility=3),
    "balanced": dict(price=35, duration=13, stops=14, hours=8, location=9, rating=8,
                     standard=3, local=3, interests=6, feasibility=8),
    "comfort": dict(price=9, duration=18, stops=19, hours=11, location=12, rating=12,
                    standard=9, local=1, interests=4, feasibility=10),
}
LABELS = dict(price="koszt grupy", duration="czas dojazdu", stops="liczba przesiadek",
              hours="godziny podróży", location="położenie względem centrum", rating="ocena gości",
              standard="standard hotelu", local="wydatki na przejazdy", interests="zgodność z zainteresowaniami",
              feasibility="wykonalność programu")


def timestamp(value):
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def fit_program(days, flight):
    arrival = timestamp(flight.outbound[-1].arrives) if flight and flight.outbound else None
    departure = timestamp(flight.inbound[0].departs) if flight and flight.inbound else None
    if not arrival and not departure:
        return days, None
    fitted, total, retained = [], 0, 0
    for day in days:
        event = day.event
        if event:
            start = timestamp(event.starts_at)
            if start and ((arrival and start < arrival) or (departure and start >= departure)):
                event = None
        stops = []
        for stop in day.stops:
            start = datetime.fromisoformat(f"{day.date}T{stop.time}")
            if (arrival and start < arrival) or (departure and (departure-start).total_seconds() < stop.visit_minutes*60):
                continue
            stops.append(stop if stops or not stop.transport else stop.model_copy(update={"transport": None}))
        total += len(day.stops) + bool(day.event)
        retained += len(stops) + bool(event)
        fitted.append(day.model_copy(update={"stops": stops, "event": event}))
    return fitted, retained/total if total else None


def measures(flight, hotel, budget, center, days, interests, fit):
    values = {}
    if any(offer and (offer.price is not None or offer.estimated_price is not None)
           and offer.currency == budget.currency for offer in (flight, hotel)):
        values["price"] = -budget.projected_total
    if flight:
        if flight.duration_minutes is not None:
            values["duration"] = -flight.duration_minutes
        if flight.stops is not None:
            values["stops"] = -flight.stops
        times = [timestamp(t) for route in (flight.outbound, flight.inbound) if route
                 for t in (route[0].departs, route[-1].arrives)]
        if times and all(times):
            values["hours"] = sum(7 <= t.hour < 23 for t in times)/len(times)
    if hotel:
        if hotel.rating is not None:
            values["rating"] = hotel.rating
        if hotel.hotel_class is not None:
            values["standard"] = hotel.hotel_class
        if center and hotel.latitude is not None and hotel.longitude is not None:
            values["location"] = -math.hypot(hotel.latitude-center.lat,
                (hotel.longitude-center.lon)*math.cos(math.radians(center.lat)))
    local = next((row for row in budget.categories if row.name == "transport lokalny"), None)
    if local and not local.unknown:
        values["local"] = -((local.verified or 0) + (local.estimated or 0))
    visits = [s for d in days for s in d.stops]
    if visits and interests:
        values["interests"] = sum(s.reason == "Pasuje do podanych zainteresowań." for s in visits)/len(visits)
    checks = [s.hours_verified for s in visits] + [s.transport is not None for d in days for s in d.stops[1:]]
    if fit is not None:
        checks.append(fit)
    if checks:
        values["feasibility"] = sum(checks)/len(checks)
    return values


def rank_style(style, pairs, requirements, center, days, budget_for, pinned=None):
    candidates = []
    weights = WEIGHTS[style].copy()
    if style == "balanced":
        weights["price"] *= float(os.getenv("OPTIMIZER_PRICE_WEIGHT", "3"))/3
        quality = float(os.getenv("OPTIMIZER_COMFORT_WEIGHT", "0.2"))/0.2
        for key in weights.keys() - {"price"}:
            weights[key] *= quality
    programs = {}
    for flight, hotel in pairs:
        chosen = [o for o in (flight, hotel) if o]
        flight_id = flight.id if flight else None
        if flight_id not in programs:
            programs[flight_id] = fit_program(days, flight)
        fitted, fit = programs[flight_id]
        budget = budget_for(chosen, requirements, fitted)
        raw = measures(flight, hotel, budget, center, fitted, requirements.interests, fit)
        missing = sum((o.price is None and o.estimated_price is None) or o.currency != budget.currency for o in chosen)
        candidates.append((chosen, fitted, budget, raw, missing))
    bounds = {}
    for key in weights:
        values = [raw[key] for _, _, _, raw, _ in candidates if key in raw]
        if values:
            bounds[key] = min(values), max(values)
    ranked = []
    for chosen, fitted, budget, raw, missing in candidates:
        if pinned is not None and {o.id for o in chosen} != pinned:
            continue
        scores = {}
        for key, value in raw.items():
            low, high = bounds[key]
            if key in ("feasibility", "interests", "hours"):
                scores[key] = value
            elif high > low:
                scores[key] = (value-low)/(high-low)
            elif key == "rating" or key == "standard":
                scores[key] = min(1, max(0, value/5))
            else:
                scores[key] = 0.5
        denominator = sum(weights[k] for k in bounds)
        score = sum(weights[k]*v for k,v in scores.items())/denominator if denominator else None
        different = sorted((k for k in scores if bounds[k][1] > bounds[k][0] and scores[k] > 0),
                           key=lambda k: -weights[k]*scores[k])
        flight = next((o for o in chosen if o.kind in TRANSPORT_KINDS), None)
        hotel = next((o for o in chosen if o.kind == "hotel"), None)
        evidence = {
            "price": f"Prognoza dla grupy wynosi {budget.projected_total:g} {budget.currency}." if budget.projected_total is not None else "",
            "duration": f"Oba kierunki zajmują łącznie {flight.duration_minutes} min." if flight else "",
            "stops": f"Liczba przesiadek w obu kierunkach: {flight.stops}." if flight else "",
            "rating": f"Ocena gości wybranego hotelu: {hotel.rating}/5." if hotel else "",
            "standard": f"Standard wybranego hotelu: {hotel.hotel_class} ★." if hotel else "",
        }
        reasons = [evidence.get(k) or "Atut w porównaniu ofert: " + LABELS[k] + "." for k in different[:2]]
        if not reasons:
            reasons = ["Brak mierzalnej przewagi w dostępnej puli."]
        order = (missing, (budget.projected_remaining or 0) < 0, -(score or 0), budget.projected_total or 0, tuple(o.id for o in chosen))
        ranked.append((order, Variant(id=style, offers=chosen, days=fitted, budget=budget,
                      score=round(score*100,1) if score is not None else None, reasons=reasons,
                      criteria={LABELS[k]: round(v,3) for k,v in scores.items()})))
    return min(ranked, key=lambda item: item[0])[1]


def offer_pairs(offers):
    """Pary dojazd (lot, pociąg lub samochód) × nocleg."""
    return list(product([o for o in offers if o.kind in TRANSPORT_KINDS] or [None],
                        [o for o in offers if o.kind == "hotel"] or [None]))
