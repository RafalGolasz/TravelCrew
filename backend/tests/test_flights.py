"""Testy bez wydawania kredytów SerpApi; mockujemy odpowiedzi zewnętrznego API."""
import pytest
from datetime import date
from fastapi import FastAPI
from fastapi.testclient import TestClient
import app.flights as flights
from app.flight_schemas import CalendarRequest


def test_date_range_and_cost_limit():
    valid = CalendarRequest(origin_iata="ktw", destination_iata="bcn", month="2027-05",
                            min_nights=4, max_nights=6, adults=2)
    assert valid.origin_iata == "KTW"
    with pytest.raises(ValueError):
        CalendarRequest(origin_iata="KTW", destination_iata="BCN", month="2027-05",
                        min_nights=3, max_nights=8)


def test_calendar_parsing_excludes_wrong_month_and_wrong_duration():
    raw = {"prices": [
        {"outbound_date":"2027-05-04", "return_date":"2027-05-08", "price":320},
        {"outbound_date":"2027-05-05", "return_date":"2027-05-12", "price":600},
        {"outbound_date":"2027-06-02", "return_date":"2027-06-06", "price":200},
    ]}
    result = flights.parse_calendar(raw, 4, date(2027,5,1), date(2027,5,31))
    assert len(result) == 1
    assert result[0].price == 320


def test_quality_sort_and_empty_details():
    options = flights.parse_options({"best_flights": [
        {"flights":[{"airline":"X","departure_airport":{"time":"2027-05-04 08:00"},"arrival_airport":{"time":"2027-05-04 11:00"}}],"total_duration":180,"price":500},
        {"flights":[{"airline":"Y"}],"total_duration":90,"price":540},
    ]})
    assert flights.rank_quality(options)[0].airline == "Y"
    assert flights.parse_options({"other_flights":None}) == []


def test_hotel_price_picks_total_with_taxes():
    assert flights.hotel_price({"total_rate":{"extracted_after_taxes_fees":701,"extracted_display_price":650}}) == 701


def test_endpoints_with_mocked_serpapi(monkeypatch):
    async def mock_api(params):
        if params["engine"] == "google_flights_calendar":
            n = int(params["round_trip_days"])
            return {"prices":[{"outbound_date":"2027-05-04", "return_date":f"2027-05-{4+n:02d}", "price":450+n}]}
        if params["engine"] == "google_hotels":
            return {"properties":[{"type":"hotel","name":"Hotel Demo","overall_rating":4.6,
                                     "total_rate":{"extracted_after_taxes_fees":880}}]}
        return {"best_flights":[{"flights":[{"airline":"Demo Airlines","departure_airport":{"time":"2027-05-04 11:00"},
                   "arrival_airport":{"time":"2027-05-04 13:10"}}],"total_duration":130,"price":500,"departure_token":"test-token123"}]}

    monkeypatch.setattr(flights, "search_serpapi", mock_api)
    service = FastAPI()
    service.include_router(flights.router)
    client = TestClient(service)

    calendar = client.post("/api/flights/calendar", json={"origin_iata":"KTW","destination_iata":"BCN",
      "month":"2027-05","min_nights":4,"max_nights":6,"adults":2,"currency":"PLN"})
    assert calendar.status_code == 200, calendar.text
    body = calendar.json()
    assert len(body["items"]) == 3
    assert body["request_count"] == 3

    session_id = body["search_id"]
    date_req = {"search_id":session_id,"departure_date":"2027-05-04","return_date":"2027-05-08"}
    details = client.post("/api/flights/details", json=date_req)
    assert details.status_code == 200, details.text
    assert details.json()["options"][0]["airline"] == "Demo Airlines"

    returned = client.post("/api/flights/return-options", json={**date_req,"departure_token":"test-token123"})
    assert returned.status_code == 200

    hotels = client.post("/api/flights/compare-hotels", json={"search_id":session_id,"city":"Barcelona"})
    assert hotels.status_code == 200, hotels.text
    assert len(hotels.json()["compared"]) == 3
    assert hotels.json()["compared"][0]["indicative_total"] is not None

    invalid = client.post("/api/flights/details", json={**date_req,"return_date":"2027-05-30"})
    assert invalid.status_code == 422
