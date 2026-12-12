"""Destination-independent discovery and ticket prices from the configured search provider."""
import asyncio
import json
import ipaddress
import socket
from html import unescape
import httpx
from html.parser import HTMLParser
from datetime import date, datetime
import re
from urllib.parse import urlsplit

from .. import search_store
from ..planning_models import Admission, LocalEvent
from .serpapi import search_serpapi, SerpApiError


def public_link(value):
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value)
        return value if parts.scheme in {"http", "https"} and parts.hostname and not parts.username else None
    except ValueError:
        return None


async def fetch(params):
    async with asyncio.timeout(12):
        return await search_serpapi(params)


def admission(details):
    options = [option for seller in details.get("admission") or [] if isinstance(seller, dict)
               for option in seller.get("options") or [] if isinstance(option, dict)
               and option.get("price") and public_link(option.get("link"))]
    if not options:
        return None
    option = next((opt for opt in options if opt.get("official_site")), options[0])
    return Admission(terms=f"{option['price']} · {option.get('title') or 'bilet'}",
                     url=option["link"], checked=date.today())


async def fill_ticket(place):
    identifier = place.id.removeprefix("maps:")
    cache_key = "admission:v1:" + identifier
    cached = await search_store.get(cache_key)
    if cached:
        place.admission = Admission.model_validate(cached)
        return
    selector = {"data": "!4m5!3m4!1s" + identifier + f"!8m2!3d{place.lat}!4d{place.lon}"} if identifier.startswith("0x") else {"place_id": identifier}
    try:
        data = await fetch({"engine": "google_maps", "type": "place", "hl": "en", **selector})
    except (TimeoutError, SerpApiError):
        return
    details = data.get("place_results") or {}
    if details.get("place_id") == identifier or details.get("data_id") == identifier:
        place.admission = admission(details)
        place.website = public_link(details.get("website")) or place.website
        if not place.admission and place.website:
            host = urlsplit(place.website).hostname
            params = {"engine": "google", "hl": "en", "q": f'site:{host} "{place.name}" tickets adult admission price'}
            try:
                result = await fetch(params)
            except (TimeoutError, SerpApiError):
                return
            inspected = False
            for row in result.get("organic_results") or []:
                url = public_link(row.get("link"))
                snippet = row.get("snippet") or ""
                if not url or urlsplit(url).hostname != host:
                    continue
                terms = official_fare(snippet)
                if not terms and not inspected:
                    inspected = True
                    terms = official_fare(" ".join(unescape(re.sub(r"<[^>]+>", " ", await public_html(url))).split()))
                if terms:
                    place.admission = Admission(terms=terms, url=url, checked=date.today())
                    break

    if place.admission:
        await search_store.put(cache_key, place.admission.model_dump(mode="json"), 86400)


def event_day(info):
    # Month/day alone can refer to a different year, especially across New Year's Eve.
    for text in (info.get("start_date") or "", info.get("when") or ""):
        match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
        if match:
            try:
                return date.fromisoformat(match[1])
            except ValueError:
                continue
        match = re.search(r"\b([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(20\d\d)\b", text)
        if match:
            try:
                return datetime.strptime(f"{match[1][:3]} {match[2]} {match[3]}", "%b %d %Y").date()
            except ValueError:
                continue
    return None


async def events(center, start, end):
    data = await fetch({"engine": "google_events", "hl": "en",
                        "q": f"Events in {center.name}, {center.country} from {start} to {end}"})
    found = {}
    for item in data.get("events_results") or []:
        day = event_day(item.get("date") or {})
        url = public_link(item.get("link")) or next((u for t in item.get("ticket_info") or []
                                                     if (u := public_link(t.get("link")))), None)
        address = " ".join(item.get("address") or [])
        if not day or not start <= day <= end or not url or not item.get("title"):
            continue
        if not re.search(r"(?<!\w)" + re.escape(center.name) + r"(?!\w)", address, re.I):
            continue
        fare = Admission(terms=str(item["price"]), url=url, checked=date.today()) if item.get("price") else None
        found[url, day] = LocalEvent(title=item["title"], starts_at=day.isoformat(), url=url, admission=fare,
                                     venue=(item.get("venue") or {}).get("name") or address)
    return list(found.values())


async def public_html(url):
    # Pin the TLS connection to a public DNS answer. Keep certificate verification on the original host.
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != parts.hostname:
        return ""
    try:
        async with asyncio.timeout(5):
            answers = await asyncio.get_running_loop().getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
            addresses = [ipaddress.ip_address(answer[4][0]) for answer in answers]
            if not addresses or not all(ip.is_global and not ip.is_multicast for ip in addresses):
                return ""
            ip = addresses[0]
            host = str(ip) if ip.version == 4 else f"[{ip}]"
            async with httpx.AsyncClient(trust_env=False) as client:
                async with client.stream("GET", parts._replace(netloc=host).geturl(),
                                         headers={"Host": parts.hostname}, extensions={"sni_hostname": parts.hostname}) as response:
                    if response.status_code != 200 or "html" not in response.headers.get("content-type", ""):
                        return ""
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 1500000:
                            break
            return body.decode("utf-8", "replace")
    except (TimeoutError, OSError, httpx.HTTPError):
        return ""


def official_fare(text):
    amount = r"(?:[€£$]\s*\d+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?\s*(?:EUR|USD|GBP|€|£))"
    match = re.search(r"\b(?:adults?|general admission|full price|standard ticket|single|inteira|inteiro|adultos?|plein tarif|normalpreis|bilet normalny)\b(?:\s*\([^)]{1,35}\))?\s*[:·|–—-]?\s*(?:from\s+|ab\s+)?" + amount, text, re.I)
    return match[0] if match else None


class EventMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.active = dict(attrs).get("type", "").lower() == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            try:
                self.blocks.append(json.loads(data))
            except ValueError:
                pass


def records(obj):
    if isinstance(obj, list):
        for child in obj:
            yield from records(child)
    elif isinstance(obj, dict):
        yield obj
        for key in ("@graph", "itemListElement", "item", "subEvent", "mainEntity"):
            yield from records(obj.get(key))


def sourced_events(page, url, city, start, end):
    markup = EventMarkup()
    markup.feed(page)
    for block in markup.blocks:
        for obj in records(block):
            types = obj.get("@type", [])
            if types == "Product" and urlsplit(url).hostname == "feverup.com":
                offers = obj.get("offers") or []
                first = offers[0] if isinstance(offers, list) and offers else offers
                place = first.get("areaServed") if isinstance(first, dict) else None
                match = re.search(r"Date:\\s*(\\d{1,2})(?:st|nd|rd|th)?\\s+([A-Za-z]+)\\s+(20\\d\\d)", obj.get("description") or "", re.I)
                if not match or not place:
                    continue
                try:
                    day = datetime.strptime(" ".join(match.groups()), "%d %B %Y").date()
                except ValueError:
                    continue
                obj = {**obj, "startDate": day.isoformat(), "location": place}
                types = "Event"
            if not any(str(t).endswith("Event") for t in (types if isinstance(types, list) else [types])):
                continue
            if any(status in str(obj.get("eventStatus", "")) for status in ("Cancelled", "Postponed", "Rescheduled")):
                continue
            loc = obj.get("location")
            address = loc.get("address") if isinstance(loc, dict) else None
            locality = address.get("addressLocality") if isinstance(address, dict) else address
            if not locality or not re.search(r"(?<!\w)" + re.escape(city) + r"(?!\w)", str(locality), re.I):
                continue
            try:
                stamp = obj["startDate"]
                when = datetime.fromisoformat(stamp).date()
            except (KeyError, ValueError, TypeError):
                continue
            if not start <= when <= end or not obj.get("name"):
                continue
            fare = None
            offers = obj.get("offers") or []
            for offer in offers if isinstance(offers, list) else [offers]:
                if not isinstance(offer, dict) or not offer.get("priceCurrency"):
                    continue
                price = offer.get("price", offer.get("lowPrice"))
                if price is not None:
                    prefix = "" if "price" in offer else "od "
                    fare = Admission(terms=f"{prefix}{price} {offer['priceCurrency']}", url=url, checked=date.today())
                    break
            yield LocalEvent(title=obj["name"], venue=loc.get("name") or city, starts_at=stamp, url=url, admission=fare)


# Known ticketing hosts can use the shared client. Other indexed hosts use pinned public addresses.
TICKET_HOSTS = {"feverup.com", "www.eventbrite.com", "www.bandsintown.com", "allevents.in", "www.ticketmaster.com"}


async def indexed_events(client, center, start, end):
    dates = f'"{start:%d %B %Y}" OR "{end:%B %Y}"'
    raw = await fetch({"engine": "google", "hl": "en",
                       "q": f'"{center.name}" concert live music tickets ({dates})'})
    urls = [link for row in raw.get("organic_results", []) if (link := public_link(row.get("link")))
            and urlsplit(link).scheme == "https" and urlsplit(link).netloc == urlsplit(link).hostname][:6]

    async def read(url):
        if urlsplit(url).netloc not in TICKET_HOSTS:
            html = await public_html(url)
            return list(sourced_events(html, url, center.name, start, end))
        try:
            async with asyncio.timeout(5):
                async with client.stream("GET", url, follow_redirects=False) as response:
                    if response.status_code != 200:
                        return []
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 2_000_000:
                            break
            return list(sourced_events(body.decode("utf-8", "replace"), url, center.name, start, end))
        except (httpx.HTTPError, TimeoutError):
            return []
    unique = {(event.title.casefold(), event.starts_at): event for batch in await asyncio.gather(*(read(url) for url in urls)) for event in batch}
    return sorted(unique.values(), key=lambda event: event.starts_at)
