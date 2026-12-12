from asyncio import run
from datetime import date, timedelta
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app import search_store
from app.main import app
from app.offers import Quote
from app.planning import compare
from app.planning_models import OfferSummary
from app.schemas import TravelRequirements


def requirements():
    start = date.today() + timedelta(days=2)
    return {
        "origin": "KTW", "destination": "BCN", "departure_date": start.isoformat(),
        "return_date": (start + timedelta(days=2)).isoformat(), "travelers": 2,
        "budget_amount": 2000, "currency": "PLN", "interests": ["architektura", "lokalna kuchnia"],
    }


def mock_external(monkeypatch):
    weather_day = (date.today() + timedelta(days=3)).isoformat()
    calls = []

    def response(request):
        calls.append(request)
        host = request.url.host
        if host == "geocoding-api.open-meteo.com":
            assert request.url.params["countryCode"] == "ES"
            raw = {"results": [{"name": "Barcelona", "country": "Spain", "latitude": 41.39, "longitude": 2.17}]}
        elif host == "public.opendatasoft.com":
            import json
            raw = {"results": [{"title_fr": "Koncert", "location_name": "Sala", "status": '{"id":1}',
                                "canonicalurl": "https://openagenda.com/test/events/concert",
                                "timings": json.dumps([{"begin": weather_day + "T20:00:00+01:00"},
                                                       {"begin": "2001-01-01T20:00:00+01:00"}])}]}
        elif host == "overpass-api.de":
            assert request.method == "POST"
            raw = {"elements": [
                {"id": 10, "type": "node", "lat": 41.39, "lon": 2.17, "tags": {"name": "Park", "leisure": "park", "fee": "no"}},
                {"id": 11, "type": "way", "center": {"lat": 41.39, "lon": 2.172}, "tags": {"name": "Muzeum", "tourism": "museum"}},
                {"id": 12, "type": "node", "lat": 41.39, "lon": 2.171,
                 "tags": {"name": "Restauracja", "amenity": "restaurant", "cuisine": "regional"}},
            ]}
        elif host == "api.open-meteo.com":
            raw = {"daily": {"time": [weather_day], "temperature_2m_max": [18],
                             "precipitation_probability_max": [80], "weather_code": [61]}}
        else:
            assert request.url.path.startswith("/routed-foot/route/v1/foot/")
            raw = {"code": "Ok", "routes": [{"distance": 200, "duration": 180}]}
        return httpx.Response(200, json=raw)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(response), **kwargs))
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(search_store, "_local", {})
    monkeypatch.delenv("OSRM_FOOT_URL", raising=False)
    monkeypatch.delenv("OVERPASS_URL", raising=False)
    return calls


def test_comparison_graph_uses_real_response_shapes_and_budget(monkeypatch):
    calls = mock_external(monkeypatch)
    candidates = [
        OfferSummary(id="economy", kind="flight", seller="A", price=500, currency="PLN",
                     fetched_at="2026-11-28T10:00:00Z", duration_minutes=440, stops=2),
        OfferSummary(id="direct", kind="flight", seller="B", price=710, currency="PLN",
                     fetched_at="2026-11-28T10:00:00Z", duration_minutes=220, stops=0),
        OfferSummary(id="hotel", kind="hotel", seller="C", price=850, currency="PLN",
                     fetched_at="2026-11-28T10:00:00Z", rating=4.2),
    ]
    result = run(compare(TravelRequirements(**requirements()), candidates, "walking"))
    assert [item.id for item in result.variants] == ["economic", "balanced", "comfort"]
    assert result.destination.name == "Barcelona"
    assert result.food and result.attractions
    assert [e.title for e in result.events] == ["Koncert"]
    economic, _, comfort = result.variants
    assert economic.budget.known_total == 1350
    assert comfort.budget.known_total == 1560
    assert economic.days[1].weather.precipitation == 80
    assert economic.days[1].stops[0].place.name == "Muzeum"
    assert economic.days[1].stops[1].transport.mode == "walking"
    assert comfort.days[1].stops[1].place.kind == "food"
    assert "transport lokalny" in economic.budget.missing
    assert 3 < len(calls) < 10


def test_profiles_and_version_approval_postgres(monkeypatch):
    import os
    database = os.getenv("TRAVELCREW_TEST_DATABASE")
    if not database:
        pytest.skip("Wymaga odizolowanej bazy testowej po migracjach.")
    mock_external(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", database)
    req = requirements()
    client = TestClient(app)
    other = TestClient(app)
    for browser in (client, other):
        registration = browser.post("/api/auth/register", json={
            "email": f"{uuid4().hex}@example.test", "password": "long-passphrase-123", "display_name": "Podróżnik",
        })
        assert registration.status_code == 201, registration.text
    params = {key: req[key] for key in ("departure_date", "return_date", "currency")}
    exact = client.post("/api/flights/exact", json={**params, "origin_iata": "KTW", "destination_iata": "BCN"})
    search_id = exact.json()["search_id"]
    for _ in range(2):
        assert client.post("/api/profile/searches", json={"search_id": search_id}).status_code == 200
    overview = client.get("/api/profile/overview").json()
    summary = overview["searches"][0]
    assert "result" not in summary and summary["origin"] == "KTW"
    archive_url = "/api/profile/searches/" + summary["id"]
    assert client.get(archive_url).json()["search_id"] == search_id
    assert other.get(archive_url).status_code == 404
    listed = client.get("/api/profile").json()
    assert [row["result"]["search_id"] for row in listed["searches"]].count(search_id) == 1
    assert all(row["result"]["search_id"] != search_id for row in other.get("/api/profile").json()["searches"])
    assert client.post("/api/profile/name", json={"display_name": "  Ola "}).json()["display_name"] == "Ola"

    target = {"kind": "hotel", "trip_route": ["KTW", "BCN"], "params": {
        "check_in_date": params["departure_date"], "check_out_date": params["return_date"],
        "adults": 2, "currency": "PLN",
    }}
    quote = Quote(id="p2-test-quote", kind="hotel", seller="Hotel partner", price=850, currency="PLN",
                  source="SerpApi", fetched_at="2026-11-28T10:00:00Z")
    run(search_store.put("quote:" + quote.id, {"quote": quote.model_dump(mode="json"), "target": target}, 300))
    comparison = client.post("/api/plan/variants", json={**req, "offer_ids": [quote.id]})
    assert comparison.status_code == 200, comparison.text
    body = {"requirements": req, "comparison_id": comparison.json()["id"], "selected_variant": "balanced"}
    created = client.post("/api/trips", json=body)
    assert created.status_code == 201, created.text
    trip_id = created.json()["id"]
    assert any(row["id"] == trip_id for row in client.get("/api/profile").json()["trips"])
    assert trip_id in [row["id"] for row in client.get("/api/profile/overview").json()["trips"]]
    path = "/api/trips/" + trip_id
    assert other.get(path).status_code == 404
    assert TestClient(app).get(path).status_code == 401
    assert other.post(path + "/claim", json={}).status_code == 404
    approval = client.post(path + "/approve-variant", json={"version": 1, "variant": "comfort"})
    assert approval.status_code == 200, approval.text
    versions = approval.json()["versions"]
    assert [item["plan"]["selected_variant"] for item in versions] == ["comfort", "balanced"]
    assert versions[0]["offers"][0]["price"] == 850
    assert client.post(path + "/approve-variant", json={"version": 1, "variant": "economic"}).status_code == 409
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT count(*) FROM trip_plan_versions WHERE trip_id = %s", (trip_id,)).fetchone() == (2,)



def test_four_calendar_lengths_require_explicit_consent(monkeypatch):
    from app import flights
    month = (date.today().replace(day=1) + timedelta(days=35)).strftime("%Y-%m")
    calls = []

    async def provider(params):
        calls.append(params["round_trip_days"])
        return {"prices": []}

    monkeypatch.setattr(flights, "search_serpapi", provider)
    monkeypatch.delenv("REDIS_URL", raising=False)
    payload = {"origin_iata": "KTW", "destination_iata": "BCN", "month": month,
               "min_nights": 3, "max_nights": 6}
    client = TestClient(app)
    assert client.post("/api/flights/calendar", json=payload).status_code == 422
    assert not calls
    result = client.post("/api/flights/calendar", json={**payload, "allow_extra_length": True})
    assert result.status_code == 200
    assert calls == [3, 4, 5, 6]
