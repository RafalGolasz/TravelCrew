import asyncio
import json
from datetime import date

import pytest

from app.planning_models import Destination, Place
from app.providers import discovery, local_fallbacks


@pytest.mark.parametrize("city,lat,lon", [("Oslo", 59.91, 10.75), ("Kyoto", 35.01, 135.77)])
def test_maps_enriches_existing_but_unpriced_places(monkeypatch, city, lat, lon):
    async def maps(params):
        if params["type"] == "place":
            return {"place_results": {"place_id": "museum", "admission": [{"options": [
                {"title": "Adult", "price": "12 EUR", "link": "https://example.com/tickets"}]}]}}
        if params["q"] == "restaurants":
            return {"local_results": []}
        return {"local_results": [{"place_id": "museum", "title": "Museum",
            "gps_coordinates": {"latitude": lat, "longitude": lon}, "types": ["Museum"]}]}

    monkeypatch.setattr(local_fallbacks, "search_serpapi", maps)
    monkeypatch.setattr(discovery, "search_serpapi", maps)
    center = Destination(name=city, lat=lat, lon=lon)
    places = [Place(id="osm:1", name="Museum", kind="attraction", category="museum", lat=lat, lon=lon)]
    found = asyncio.run(local_fallbacks.fill_places(center, places))
    assert len(found) == 1 and found[0].admission.terms == "12 EUR · Adult"


def test_structured_events_filter_city_and_year():
    event = {"@type": "MusicEvent", "name": "Concert", "startDate": "2027-01-02T20:00:00",
             "location": {"name": "Hall", "address": {"addressLocality": "Oslo"}},
             "offers": {"price": 250, "priceCurrency": "NOK"}}
    page = '<script type="application/ld+json">' + json.dumps([event, dict(event, startDate="2026-01-02")]) + '</script>'
    def results(city):
        return list(discovery.sourced_events(page, "https://example.com/event", city, date(2026,12,31), date(2027,1,4)))
    assert len(results("Oslo")) == 1 and results("Oslo")[0].admission.terms == "250 NOK"
    assert not results("Tokyo")
