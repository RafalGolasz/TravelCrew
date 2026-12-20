"""Dojazd samochodem i pociągiem. Bez sieci: geokodowanie, OSRM i SerpApi są symulowane."""
import asyncio
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.ground as ground
from app.planning import budget_for
from app.planning_models import Destination, OfferSummary
from app.ranking import offer_pairs, rank_style
from app.schemas import TravelRequirements
from app.trips import SelectedOffers, resolve_offers

START = date.today() + timedelta(days=30)
END = START + timedelta(days=3)

# Kształt odpowiedzi google_maps_directions (travel_mode=3) zarejestrowany z SerpApi, skrócony.
TRANSIT = {"directions": [
    {"travel_mode": "Transit", "start_time": "07:49", "end_time": "09:59", "duration": 7800, "trips": [
        {"travel_mode": "Transit", "title": "EIC1350 Zakopane",
         "start_stop": {"name": "Warszawa Zachodnia", "time": "07:49"},
         "end_stop": {"name": "Kraków Główny", "time": "09:59"},
         "service_run_by": {"name": "PKP Intercity SA", "link": "https://www.intercity.pl/pl/"}}]},
    {"travel_mode": "Transit", "start_time": "22:10", "end_time": "06:05", "duration": 28500, "trips": [
        {"travel_mode": "Transit", "title": "IC 100", "start_stop": {"name": "Warszawa Centralna", "time": "22:10"},
         "end_stop": {"name": "Katowice", "time": "02:30"}, "service_run_by": {"name": "PKP Intercity SA"}},
        {"travel_mode": "Walking", "title": "Przejście"},
        {"travel_mode": "Transit", "title": "KŚ S1", "start_stop": {"name": "Katowice", "time": "05:00"},
         "end_stop": {"name": "Kraków Główny", "time": "06:05"}, "service_run_by": {"name": "Koleje Śląskie"}}]},
    {"travel_mode": "Transit", "trips": [{"title": "Bez godzin", "start_stop": {"name": "A"}, "end_stop": {"name": "B"}}]},
    {"travel_mode": "Driving", "duration": 12000, "trips": []},
]}


def client():
    from app.flights import router as flights_router
    api = FastAPI()
    api.include_router(ground.router)
    api.include_router(flights_router)
    return TestClient(api)


def requirements(**changes):
    return TravelRequirements(**{"origin": "Warszawa", "destination": "Kraków", "departure_date": START,
                                 "return_date": END, "travelers": 2, "budget_amount": 3000, "currency": "PLN", **changes})


def test_train_parsing_handles_changes_walking_and_midnight():
    options = ground.parse_trains(TRANSIT, START)
    assert len(options) == 2  # pomija połączenie bez godzin i wynik samochodowy
    direct, night = options
    assert direct["changes"] == 0 and direct["duration_minutes"] == 130
    assert direct["departs"] == f"{START} 07:49" and direct["operator_url"] == "https://www.intercity.pl/pl/"
    assert night["changes"] == 1 and [leg["title"] for leg in night["legs"]] == ["IC 100", "KŚ S1"]
    assert night["arrives"] == f"{START + timedelta(days=1)} 06:05"


def test_fuel_cost_counts_both_ways_and_extra_cars():
    assert ground.fuel_cost(300, 7, 6, 2) == 252.0
    assert ground.fuel_cost(300, 7, 6, 6) == 504.0  # 6 osób = 2 samochody


def test_car_search_returns_estimate_and_resolves_for_planning(monkeypatch):
    async def destination(client, text):
        return Destination(name=text, lat=52.2 if text == "Warszawa" else 50.06, lon=21.0 if text == "Warszawa" else 19.94)

    async def route(client, start, end):
        # Jeden odcinek A2 w Polsce poza płatnymi fragmentami: bez winiet i bez ostrzeżeń.
        return {"distance": 295_400, "duration": 10_800, "legs": [{"steps": [
            {"ref": "S7", "distance": 295_400, "geometry": {"coordinates": [[21.0, 52.2], [20.5, 51.2], [19.94, 50.06]]}}]}]}

    monkeypatch.setattr(ground.local_data, "destination", destination)
    monkeypatch.setattr(ground.local_data, "driving_route", route)
    response = client().post("/api/ground/search", json={
        "mode": "car", "origin": " Warszawa ", "destination": "Kraków", "departure_date": str(START),
        "return_date": str(END), "adults": 2, "currency": "PLN", "fuel_consumption": 7, "fuel_price": 6.2,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    car = body["car"]
    assert car["kind"] == "car" and car["price"] is None
    assert car["estimated_price"] == ground.fuel_cost(295.4, 7, 6.2, 2)
    assert car["duration_minutes"] == 360 and car["distance_km"] == 295.4
    assert body["session"]["transport"] == "car" and body["session"]["origin_iata"] == "Warszawa"
    assert car["cost_breakdown"][0]["label"].startswith("Paliwo") and car["cost_warnings"] == []
    assert "Warszawa" in body["note"]

    selected = SelectedOffers(**requirements().model_dump(), offer_ids=[car["id"]])
    resolved = asyncio.run(resolve_offers(selected))
    assert resolved[0]["quote"]["id"] == car["id"]
    with pytest.raises(Exception, match="Trasa"):
        asyncio.run(resolve_offers(SelectedOffers(**requirements(destination="Gdańsk").model_dump(), offer_ids=[car["id"]])))


def test_car_search_requires_fuel_price_and_distinct_cities():
    api = client()
    base = {"mode": "car", "origin": "Warszawa", "destination": "Kraków", "departure_date": str(START), "return_date": str(END)}
    assert api.post("/api/ground/search", json=base).status_code == 422
    assert api.post("/api/ground/search", json={**base, "destination": "warszawa", "fuel_price": 6}).status_code == 422


def test_train_search_and_offer(monkeypatch):
    calls = []

    async def serpapi(params):
        calls.append(params)
        return TRANSIT

    monkeypatch.setattr(ground, "search_serpapi", serpapi)
    api = client()
    response = api.post("/api/ground/search", json={
        "mode": "train", "origin": "Warszawa", "destination": "Kraków", "departure_date": str(START),
        "return_date": str(END), "adults": 3, "currency": "PLN",
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert [c["start_addr"] for c in calls] == ["Warszawa", "Kraków"]
    assert all(c["travel_mode"] == 3 and c["prefer"] == "train" for c in calls)
    assert len(body["outbound"]) == 2 and len(body["inbound"]) == 2 and body["car"] is None
    search_id = body["session"]["search_id"]

    wrong = api.post("/api/ground/train-offer", json={
        "search_id": search_id, "outbound_ref": body["inbound"][0]["ref"], "return_ref": body["inbound"][0]["ref"]})
    assert wrong.status_code == 422

    offer = api.post("/api/ground/train-offer", json={
        "search_id": search_id, "outbound_ref": body["outbound"][0]["ref"], "return_ref": body["inbound"][1]["ref"],
        "ticket_price_per_person": 150})
    assert offer.status_code == 200, offer.text
    quote = offer.json()
    assert quote["kind"] == "train" and quote["price"] is None and quote["estimated_price"] == 450
    assert quote["stops"] == 1 and quote["outbound"][0]["number"] == "EIC1350 Zakopane"
    assert quote["booking"]["label"] == "Strona przewoźnika"

    unpriced = api.post("/api/ground/train-offer", json={
        "search_id": search_id, "outbound_ref": body["outbound"][0]["ref"], "return_ref": body["inbound"][0]["ref"]}).json()
    assert unpriced["estimated_price"] is None
    resolved = asyncio.run(resolve_offers(
        SelectedOffers(**requirements(travelers=3).model_dump(), offer_ids=[unpriced["id"]])))
    assert resolved[0]["target"]["kind"] == "train"


def test_ground_offers_feed_budget_and_ranking():
    req = requirements()
    car = OfferSummary(id="car", kind="car", seller="Własny samochód", price=None, estimated_price=250,
                       currency="PLN", fetched_at="2026-12-20", duration_minutes=360, stops=0)
    train = OfferSummary(id="train", kind="train", seller="PKP", price=None, currency="PLN",
                         fetched_at="2026-12-20", duration_minutes=260, stops=0)
    hotel = OfferSummary(id="hotel", kind="hotel", seller="Hotel", price=900, currency="PLN", fetched_at="2026-12-20")

    budget = budget_for([car, hotel], req)
    row = next(c for c in budget.categories if c.name == "dojazd")
    assert row.estimated == 250 and row.verified is None and not row.unknown
    assert budget.known_total == 900 and "dojazd" not in budget.missing

    unpriced = budget_for([train, hotel], req)
    assert "dojazd" in unpriced.missing

    pairs = offer_pairs([car, train, hotel])
    assert {pair[0].id for pair in pairs} == {"car", "train"}
    economic = rank_style("economic", pairs, req, None, [], budget_for)
    assert [o.id for o in economic.offers] == ["car", "hotel"]  # znany szacunek wygrywa z nieznaną ceną


def test_plan_accepts_only_one_transport():
    from app import search_store
    target = {"params": {"departure_date": str(START), "return_date": str(END), "adults": 2, "currency": "PLN"},
              "trip_route": ["Warszawa", "Kraków"]}

    async def scenario():
        for id_, kind in (("c1", "car"), ("t1", "train")):
            await search_store.put(f"quote:{id_}", {"quote": {"id": id_, "kind": kind}, "target": {**target, "kind": kind}}, 60)
        await resolve_offers(SelectedOffers(**requirements().model_dump(), offer_ids=["c1", "t1"]))

    with pytest.raises(Exception, match="jeden dojazd"):
        asyncio.run(scenario())


def test_geocoder_asks_in_polish_and_prefers_the_real_city():
    """Regresja: "Rzym" wskazywał wieś na Podkarpaciu, a "Warszawa" dzielnicę w Ohio."""
    import httpx
    from app.providers import local_data

    answers = {
        "Rzym": [
            {"name": "Rzym", "country": "Polska", "latitude": 49.82, "longitude": 21.5, "feature_code": "PPL"},
            {"name": "Rzym", "country": "Włochy", "latitude": 41.89, "longitude": 12.51,
             "feature_code": "PPLC", "population": 2318895},
        ],
        "Warszawa": [
            {"name": "Warszawa Neighborhood Historic District", "country": "Stany Zjednoczone",
             "latitude": 41.46, "longitude": -81.64, "feature_code": "PRK"},
            {"name": "Warszawa", "country": "Polska", "latitude": 52.23, "longitude": 21.01,
             "feature_code": "PPLC", "population": 1702139},
        ],
        "Krakow": [
            {"name": "Krakow", "country": "Stany Zjednoczone", "latitude": 44.76, "longitude": -88.25,
             "feature_code": "PPL", "population": 354},
            {"name": "Kraków", "country": "Polska", "latitude": 50.06, "longitude": 19.94,
             "feature_code": "PPLA", "population": 816614},
        ],
    }
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"results": answers[request.url.params["name"]]})

    async def lookup(name):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await local_data.destination(client, name)

    assert asyncio.run(lookup("Rzym")).country == "Włochy"
    assert asyncio.run(lookup("Warszawa")).lat == 52.23
    assert asyncio.run(lookup("Krakow")).name == "Kraków"  # bez polskich znaków też trafia
    assert all(params["language"] == "pl" for params in seen)
