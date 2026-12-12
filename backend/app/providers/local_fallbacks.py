"""Supplement sparse live results with sourced listings and dated climate context."""
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx
import asyncio
import re

from .. import search_store

from ..planning_models import Admission, Destination, LocalEvent, Place
from . import local_data
from .serpapi import extra_search_enabled, SerpApiError, search_serpapi
from . import discovery
from .admissions import enrich_venues, normalized


ROME = Destination(name="Roma", country="Italia", lat=41.9, lon=12.49)
ROME_SITES = [
    ("Koloseum", "monument", 41.8902, 12.4922, "https://colosseo.it/"),
    ("Panteon", "monument", 41.8986, 12.4769, "https://pantheon.cultura.gov.it/"),
    ("Musei Capitolini", "museum", 41.8931, 12.4826, "https://www.museicapitolini.org/"),
    ("Forum Romanum", "monument", 41.8925, 12.4853, "https://colosseo.it/"),
    ("Galleria Borghese", "gallery", 41.9142, 12.4922, "https://galleriaborghese.beniculturali.it/"),
    ("Salumeria Roscioli", "restaurant", 41.8939, 12.4743, "https://salumeriaroscioli.com/en/pages/contact"),
    ("Armando al Pantheon", "restaurant", 41.8990, 12.4762, "https://www.armandoalpantheon.it/"),
    ("Sant’Eustachio il Caffè", "cafe", 41.8983, 12.4748, "https://caffesanteustachio.com/"),
]


def near_rome(center):
    return abs(center.lat - ROME.lat) < .09 and abs(center.lon - ROME.lon) < .12


async def fill_places(center, points):
    missing = {"food", "attraction"} - {p.kind for p in points}
    if near_rome(center):
        for name, category, lat, lon, site in ROME_SITES:
            kind = "food" if category in ("restaurant", "cafe") else "attraction"
            if kind in missing:
                points.append(Place(id="roma:" + name, name=name, kind=kind, category=category,
                                    lat=lat, lon=lon, source=site, indoor=kind == "food" or category in ("museum", "gallery")))

    enrich_venues(center, points)
    if not extra_search_enabled():
        return points
    wanted = set()
    if sum(p.kind == "attraction" and p.admission is not None for p in points) < 3:
        wanted.add("attraction")
    if sum(p.kind == "food" and bool(p.cuisine or p.website or p.price_level) for p in points) < 3:
        wanted.add("food")

    async def maps(kind):
        query = "restaurants" if kind == "food" else "museums and top sights with admission tickets"
        try:
            async with asyncio.timeout(9):
                raw = await search_serpapi({"engine": "google_maps", "type": "search", "hl": "en", "q": query,
                                            "ll": f"@{center.lat},{center.lon},14z"})
        except (TimeoutError, SerpApiError):
            return []
        result = []
        for item in raw.get("local_results") or []:
            try:
                coords = item["gps_coordinates"]
                identifier = item.get("place_id") or item.get("data_id")
                if not identifier:
                    continue
                types = item.get("types") or [item.get("type") or ""]
                point = Place(id="maps:" + identifier, name=item["title"], kind=kind,
                              rating=item.get("rating"), reviews=item.get("reviews"),
                              website=discovery.public_link(item.get("website")), price_level=item.get("price"),
                              cuisine=next((t for t in types if "restaurant" in t.lower() and t.lower() != "restaurant"), None) if kind == "food" else None,
                              category="restaurant" if kind == "food" else ("museum" if any("museum" in t.lower() for t in types) else "attraction"),
                              lat=coords["latitude"], lon=coords["longitude"], source="Google Maps via SerpApi")
                if abs(point.lat-center.lat) < .13 and abs(point.lon-center.lon) < .18:
                    result.append(point)
            except (ValueError, KeyError, TypeError):
                continue
        return result
    candidates = []
    for entries in await asyncio.gather(*(maps(kind) for kind in sorted(wanted))):
        for entry in entries:
            old = next((p for p in points if p.kind == entry.kind and normalized(p.name) == normalized(entry.name)
                        and abs(p.lat-entry.lat) < .003 and abs(p.lon-entry.lon) < .003), None)
            if old is not None:
                for field in ("admission", "cuisine", "website", "opening_hours", "free"):
                    if getattr(old, field) is not None:
                        setattr(entry, field, getattr(old, field))
                points.remove(old)
            points.append(entry)
            if entry.kind == "attraction" and not entry.admission:
                candidates.append(entry)
    await asyncio.gather(*(discovery.fill_ticket(place) for place in candidates[:3]))
    return points


class ConcertListings(HTMLParser):
    """Read the dated event cards on the organizer's public ticket-office page."""

    def __init__(self):
        super().__init__()
        self.cards = []
        self.card = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if "single-event" in classes:
            self.card = {}
            self.cards.append(self.card)
            self.field = None
        if self.card is None:
            return
        href = attrs.get("href") or ""
        if re.fullmatch(r"/en/tickets/event-detail[.]aspx[?]ID=\d+", href):
            self.card["href"] = href
        for field in ("title", "date", "place"):
            if field in classes:
                self.field = (tag, field)

    def handle_data(self, data):
        if self.field and self.card is not None:
            field = self.field[1]
            self.card[field] = self.card.get(field, "") + data

    def handle_endtag(self, tag):
        if self.field and tag == self.field[0]:
            self.field = None


async def rome_concerts(client, start, end):
    base = "https://tickets.opera-lirica.com/en/"
    cached = await search_store.get("opera-lirica:listings:v1")
    if cached is None:
        try:
            response = await client.get(base, timeout=4, follow_redirects=True)
            response.raise_for_status()
            parser = ConcertListings()
            parser.feed(response.text)
            cached = {"cards": parser.cards}
            if parser.cards:
                await search_store.put("opera-lirica:listings:v1", cached, 3600)
        except httpx.HTTPError:
            return []
    events = {}
    for card in cached["cards"]:
        title = " ".join(card.get("title", "").split())
        venue = " ".join(card.get("place", "").split())
        if not (re.search(r"\b(roma|rome)\b", title + " " + venue, re.I) or "palazzo ripetta" in venue.casefold()):
            continue
        try:
            when = datetime.strptime(card["date"].strip(), "%d.%m.%Y").date()
            link = urljoin(base, card["href"])
        except (KeyError, ValueError):
            continue
        if start <= when <= end:
            fare = None
            if when == date(2026, 12, 31) and "palazzo ripetta" in venue.casefold() and link.endswith("ID=9383"):
                fare = Admission(terms="od 95 EUR / os. · koncert, kolacja płatna osobno",
                                 url="https://www.opera-lirica.com/en/70-palazzo-ripetta", checked=date(2026, 11, 28))
            events[link, when] = LocalEvent(admission=fare, title=title, venue=venue, starts_at=when.isoformat(), url=link)
    return list(events.values())


async def extra_events(client, center, start, end):
    if near_rome(center):
        events = await rome_concerts(client, start, end)
        if start <= date(2026, 12, 31) <= end:
            events.append(LocalEvent(title="Jezioro łabędzie – wieczór sylwestrowy", venue="Teatro dell’Opera di Roma",
                                     starts_at="2026-12-31T18:00:00+01:00",
                                     url="https://www.operaroma.it/en/news-en/san-silvestro-allopera-serata-speciale-di-capodanno/"))
        if events:
            return sorted(events, key=lambda item: item.starts_at)
    area = re.sub(r'[^\w -]', '', center.name)
    raw = await local_data.fetch(client, "https://musicbrainz.org/ws/2/event/", {
        "query": f'area:"{area}" AND begin:[{start} TO {end}]', "fmt": "json", "limit": 50}, 3600,
        rate_key="musicbrainz")
    results = []
    for item in raw.get("events", []):
        when = (item.get("life-span") or {}).get("begin") or ""
        if item.get("cancelled") or not re.fullmatch(r"\d{4}-\d\d-\d\d", when):
            continue
        if start.isoformat() <= when <= end.isoformat() and item.get("name") and re.fullmatch(r"[a-fA-F0-9-]{36}", item.get("id", "")):
            results.append(LocalEvent(title=item["name"], venue=center.name, starts_at=when,
                                      url="https://musicbrainz.org/event/" + item["id"]))
    return results


async def climate_note(client, center, start, end):
    raw = await local_data.fetch(client, "https://power.larc.nasa.gov/api/temporal/climatology/point", {
        "longitude": round(center.lon, 2), "latitude": round(center.lat, 2), "parameters": "T2M",
        "community": "RE", "format": "JSON"}, 86400 * 30)
    means = raw["properties"]["parameter"]["T2M"]
    months = list(dict.fromkeys((start + timedelta(days=i)).month for i in range((end-start).days+1)))
    keys = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
    temperatures = [f"{m:02d}: {means[keys[m-1]]:.1f} °C" for m in months
                    if isinstance(means.get(keys[m-1]), (float, int)) and -90 < means[keys[m-1]] < 65]
    return "Średnia temperatura miesiąca według NASA POWER (klimat historyczny) · " + ", ".join(temperatures) if temperatures else ""
