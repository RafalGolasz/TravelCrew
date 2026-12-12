import httpx
from datetime import date, timedelta

from fastapi.testclient import TestClient

import app.flights as flights
import app.offers as offers
import app.providers.serpapi as serpapi
from app.main import app


def test_exact_dates_booking_and_group_validation(monkeypatch):
    today = date.today()
    departure, returning = today + timedelta(days=20), today + timedelta(days=24)
    stamp = "2026-11-28T11:40:00+00:00"
    params = {
        "origin_iata": "KTW", "destination_iata": "BCN", "adults": 2,
        "departure_date": str(departure), "return_date": str(returning), "currency": "PLN",
    }
    seen = []

    async def mock_provider(query):
        seen.append(query)
        if query.get("engine") == "google_hotels":
            if query.get("property_token"):
                return {"prices": [{"source": "Hotel partner", "num_guests": 2,
                    "link": "https://example.com/rate", "total_rate": {"extracted_lowest": 700}}]}
            return {"properties": [{"name": "Hotel A", "property_token": "demo-hotel",
                "link": "https://example.com/property", "total_rate": {"extracted_lowest": 650}}]}
        if query.get("booking_token"):
            return {"_travelcrew_fetched_at": stamp, "booking_options": [
                {"together": {"book_with": "Carrier", "price": 420, "booking_request": {
                    "url": "https://www.google.com/travel/clk/f", "post_data": "u=a%2Bb",
                }}},
                {"together": {"book_with": "Partner", "price": 450, "booking_request": {
                    "url": "javascript:alert(1)",
                }}},
            ]}
        returning_leg = "departure_token" in query
        return {"best_flights": [{"flights": [{"airline": "Carrier",
                "flight_number": "XX102" if returning_leg else "XX101"}],
            "booking_token" if returning_leg else "departure_token": "opaque-token"}]}

    monkeypatch.setattr(flights, "search_serpapi", mock_provider)
    monkeypatch.setattr(offers, "search_serpapi", mock_provider)
    client = TestClient(app)
    session = client.post("/api/flights/exact", json=params)
    assert session.status_code == 200
    assert session.json()["items"][0]["price"] is None
    assert not seen
    assert client.post("/api/flights/exact", json={**params, "adults": 10}).status_code == 422
    dates = {key: params[key] for key in ("departure_date", "return_date")}
    dates["search_id"] = session.json()["search_id"]
    outbound = client.post("/api/flights/details", json=dates).json()
    token = outbound["options"][0]["departure_token"]
    reply = client.post("/api/flights/return-options", json={**dates, "departure_token": token})
    ref = reply.json()["options"][0]["offer_ref"]
    quotes = client.get(f"/api/flights/offers/{ref}").json()["offers"]
    assert quotes[0]["booking"]["fields"] == [["u", "a+b"]]
    assert quotes[0]["fetched_at"] == stamp
    assert quotes[1]["booking"] is None

    hotels = client.post("/api/flights/compare-hotels", json={
        "search_id": dates["search_id"], "city": "Barcelona",
    }).json()
    hotel = hotels["compared"][0]["hotel"]
    assert hotel["url"] == "https://example.com/property"
    hotel_quote = client.get(f"/api/flights/offers/{hotel['offer_ref']}").json()["offers"][0]
    assert hotel_quote["booking"]["url"] == "https://example.com/rate"
    assert hotel_quote["title"] == "Hotel A"
    assert client.post("/api/plan/complete", json={
        "origin": "KTW", "destination": "LIS", "travelers": 2, "budget_amount": 1000, "currency": "PLN",
        **dates, "offer_ids": [quotes[0]["id"]],
    }).status_code == 422


def test_cache_preserves_timestamp_and_counts_http_requests(monkeypatch):
    calls = []
    departure = date.today() + timedelta(days=45)
    returning = departure + timedelta(days=4)
    transport = httpx.MockTransport(lambda req: (
        calls.append(req.url.path) or httpx.Response(200, json={
            "search_metadata": {"processed_at": "2026-11-27 08:00:00 UTC"},
            "prices": [{"outbound_date": str(departure), "return_date": str(returning), "price": 432}],
        })
    ))
    async_client = httpx.AsyncClient
    monkeypatch.setattr(serpapi.httpx, "AsyncClient", lambda **kw: async_client(transport=transport, **kw))
    monkeypatch.setenv("SERPAPI_API_KEY", "mock")
    monkeypatch.delenv("REDIS_URL", raising=False)
    client = TestClient(app)
    body = {"origin_iata": "WAW", "destination_iata": "OSL", "min_nights": 4, "max_nights": 4,
            "month": departure.strftime("%Y-%m")}
    first = client.post("/api/flights/calendar", json=body)
    second = client.post("/api/flights/calendar", json=body)
    assert first.status_code == second.status_code == 200
    assert [first.headers["x-serpapi-requests"], second.headers["x-serpapi-requests"]] == ["1", "0"]
    assert first.json()["fetched_at"] == second.json()["fetched_at"] == "2026-11-27T08:00:00+00:00"
    assert calls == ["/search.json"]


def test_refresh_preserves_prior_quote_and_marks_unconfirmed(monkeypatch):
    import asyncio
    departure = date.today() + timedelta(days=15)
    target = {"kind": "hotel", "params": {
        "engine": "google_hotels", "check_in_date": str(departure), "adults": 2, "currency": "PLN",
    }}
    previous = offers.Quote(id="old", kind="hotel", seller="Original seller", price=707,
                            currency="PLN", fetched_at="2026-11-27T08:00:00+00:00", source="SerpApi")
    entry = {"target": target, "quote": previous.model_dump(mode="json")}

    async def different_seller(params):
        assert params["no_cache"] is True
        return {"prices": [{"source": "Alternative", "total_rate": {"extracted_lowest": 650}}]}

    monkeypatch.setattr(offers, "search_serpapi", different_seller)
    new = asyncio.run(offers.refresh_quote(entry))
    assert new["quote"]["status"] == "unconfirmed"
    assert new["quote"]["price"] is None
    assert entry["quote"]["price"] == 707


def test_exact_search_passes_new_year_dates_to_both_engines(monkeypatch):
    start = date(date.today().year, 12, 31)
    end = start + timedelta(days=4)
    requests = {}

    async def provider(params):
        engine = params["engine"]
        requests[engine] = params
        if engine == "google_hotels":
            return {"properties": [
                {"name": "Hotel z ceną", "total_rate": {"extracted_after_taxes_fees": 1900}},
                {"name": "Hotel bez podanej sumy", "property_token": "hotel-fixture"},
            ]}
        return {"best_flights": [{"price": 900, "flights": [{"airline": "Fixture Airline"}]}]}

    monkeypatch.setattr(flights, "search_serpapi", provider)
    monkeypatch.delenv("REDIS_URL", raising=False)
    client = TestClient(app)
    dates = {"departure_date": start.isoformat(), "return_date": end.isoformat()}
    session = client.post("/api/flights/exact", json={
        "origin_iata": "KTW", "destination_iata": "FCO", "adults": 2, "currency": "PLN", **dates,
    }).json()
    assert session["items"][0]["nights"] == 4
    refs = {"search_id": session["search_id"]}
    flight_result = client.post("/api/flights/details", json={**refs, **dates})
    hotel_result = client.post("/api/flights/compare-hotels", json={**refs, "city": "Rzym"})
    assert flight_result.json()["options"][0]["price"] == 900
    assert hotel_result.json()["compared"][0]["hotel"]["price_total"] == 1900
    assert hotel_result.json()["compared"][0]["alternatives"][0]["price_total"] is None
    assert requests["google_flights"]["outbound_date"] == start.isoformat()
    assert requests["google_flights"]["return_date"] == end.isoformat()
    assert requests["google_hotels"]["check_in_date"] == start.isoformat()
    assert requests["google_hotels"]["check_out_date"] == end.isoformat()
    assert requests["google_hotels"]["q"] == "hotels Rzym"
    assert all(params["currency"] == "PLN" and params["adults"] == 2 for params in requests.values())
