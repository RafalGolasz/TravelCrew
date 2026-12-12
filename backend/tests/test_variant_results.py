import asyncio
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app import offers
from app.planning import budget_for, optimize
from app.planning_models import Admission, Comparison, Day, Destination, LocalEvent, OfferSummary, Place, Stop
from app.schemas import TravelRequirements
from app.trips import check_budget


def req(**changes):
    return TravelRequirements(**{"origin": "KTW", "destination": "FCO", "departure_date": "2027-01-01",
                                 "return_date": "2027-01-04", "travelers": 2, "budget_amount": 4500,
                                 "currency": "PLN", **changes})


def quote(id_, kind, price, **data):
    return OfferSummary(id=id_, kind=kind, seller=id_, price=price, currency="PLN", fetched_at="2026-11-28", **data)


def test_single_pair_and_group_budget_acceptance():
    requirements = req(estimates_per_person={"food": 1000, "local": 300, "tickets": 500, "other": 500})
    pool = [quote("flight", "flight", 2854), quote("stay", "hotel", 824)]
    result = optimize({"requirements": requirements, "offers": pool})
    comparison = Comparison(**result, fetched_at="2026-11-28")
    assert "jedna kombinacja" in result["notices"][0]
    for variant in comparison.variants:
        budget = variant.budget
        assert [q.id for q in variant.offers] == ["flight", "stay"]
        assert (budget.known_total, budget.estimated_total, budget.projected_total, budget.projected_remaining) == (3678, 4600, 8278, -3778)
        assert variant.reasons and 0 <= variant.score <= 100
        assert all(0 <= v <= 1 for v in variant.criteria.values())
    with pytest.raises(HTTPException):
        check_budget(comparison, "economic", requirements, False)
    check_budget(comparison, "economic", requirements, True)
    with pytest.raises(HTTPException):
        check_budget(comparison, "economic", req(strict_budget=True), True)


def test_final_admission_price_changes_feasible_pair():
    requirements = req(budget_amount=510)
    fare = Admission(amount_per_person=100, currency="PLN", terms="Bilet", checked=date(2026,11,28), url="https://example.org/")
    place = Place(id="m", name="Muzeum", lat=1, lon=1, category="museum", kind="attraction", admission=fare)
    visit = Day(date=date(2027,1,2), stops=[Stop(time="10:00", place=place)])
    pool = [quote("f","flight",100), quote("low","hotel",150,rating=3), quote("high","hotel",300,rating=5)]
    state = {"requirements": requirements, "offers": pool}
    seeds = optimize(state)["variants"]
    for v in seeds:
        v.days = [visit]
    assert seeds[-1].offers[-1].id == "high"
    variants = optimize({**state,"variants":seeds})["variants"]
    assert all(v.offers[-1].id == "low" and v.budget.projected_total == 450 for v in variants)


def test_soft_quality_criteria_and_arrival_collision():
    leg = dict(number="X1",origin="KTW",destination="FCO",departs="2027-01-01 13:00",arrives="2027-01-01 16:00",airline="Test")
    early = quote("early","flight",200,outbound=[{**leg,"departs":"2027-01-01 08:00","arrives":"2027-01-01 11:00"}])
    late = quote("late","flight",200,outbound=[leg])
    distant = quote("far","hotel",200,hotel_class=2,latitude=2,longitude=1)
    central = quote("near","hotel",200,hotel_class=4,latitude=1,longitude=1)
    state = dict(requirements=req(), offers=[late,early,distant,central], destination=Destination(name="City",lat=1,lon=1))
    seeds = optimize(state)["variants"]
    for v in seeds:
        v.days = [Day(date=date(2027,1,1), event=LocalEvent(title="Koncert",venue="Sala",starts_at="2027-01-01T14:00",url="https://example.org/"))]
    comfort = optimize({**state,"variants":seeds})["variants"][-1]
    assert [o.id for o in comfort.offers] == ["early","near"]
    assert comfort.days[0].event
    assert 'wykonalność programu' in comfort.criteria


def test_no_amount_and_currency_mismatch():
    requirements = req()
    foreign = quote("other","hotel",100).model_copy(update={"currency":"EUR"})
    empty = budget_for([foreign], requirements)
    assert empty.projected_total is None and empty.projected_remaining is None
    assert "nocleg" in empty.missing
    assert budget_for([],req(estimates_per_person={"local":Decimal("0")})).projected_total == 0


def test_hotel_group_price_and_room_provenance(monkeypatch):
    async def provider(params):
        return {"address":"Via Test", "prices":[{"source":"Test", "num_guests":2, "room_name":"Double",
                "rate_per_night":{"extracted_lowest":100}, "total_rate":{"extracted_lowest":300},
                "link":"https://example.org/room"}]}
    monkeypatch.setattr(offers,"provider",provider)
    target={"kind":"hotel","name":"Hotel","hotel_class":4,"params":{"check_in_date":"2027-01-01",
            "check_out_date":"2027-01-04","adults":2,"currency":"PLN","property_token":"property"}}
    item=asyncio.run(offers.list_quotes(target,refresh=True)).offers[0]
    summary=OfferSummary.model_validate(item.model_dump())
    assert (summary.price,summary.travelers,summary.nights,summary.room)==(300,2,3,"Double")
    assert summary.booking.url=="https://example.org/room" and summary.journey_key



def test_balanced_weights_change_choice_without_changing_prices(monkeypatch):
    state = {"requirements": req(), "offers": [
        quote("cheap","flight",100,stops=2,duration_minutes=700),
        quote("fast","flight",220,stops=0,duration_minutes=120), quote("hotel","hotel",200)]}
    monkeypatch.setenv("OPTIMIZER_PRICE_WEIGHT", "30")
    cheap = optimize(state)["variants"][1]
    monkeypatch.setenv("OPTIMIZER_PRICE_WEIGHT", "0.3")
    fast = optimize(state)["variants"][1]
    assert (cheap.offers[0].id, cheap.budget.projected_total) == ("cheap", 300)
    assert (fast.offers[0].id, fast.budget.projected_total) == ("fast", 420)


def test_program_refresh_reuses_stored_alternatives(monkeypatch):
    from uuid import uuid4
    from types import SimpleNamespace
    from app import trips
    from app.schemas import PlanResponse
    requirements = req()
    pool = [quote("budget", "hotel", 100, rating=3), quote("comfort", "hotel", 300, rating=5)]
    state = dict(requirements=requirements, offers=pool)
    comparison = Comparison(**optimize(state), fetched_at="2026-11-29")
    plan = PlanResponse(status="ready", requirements=requirements, comparison=comparison, selected_variant="comfort")
    choices = [{"quote": o.model_dump(mode="json")} for o in pool]
    row = (1, None, plan.model_dump(mode="json"), choices[1:], choices)
    monkeypatch.setattr(trips, "latest_version", lambda *_: row)

    async def observed(req_, offered, mode):
        assert [o.id for o in offered] == ["budget", "comfort"]
        return comparison

    monkeypatch.setattr(trips, "compare", observed)
    monkeypatch.setattr(trips, "store_refresh", lambda trip_id, current, plan, offers, choices, user: (plan, offers))
    updated, selected = asyncio.run(trips.refresh_program(uuid4(), trips.RefreshTrip(version=1), SimpleNamespace(id=uuid4())))
    assert updated["selected_variant"] == "comfort" and selected == choices[1:]
