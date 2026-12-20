"""Read-only adapters for destinations, local places, weather and road routing."""
import asyncio
import hashlib
from html import unescape
import json
import os
import re
import unicodedata
from datetime import date, datetime, timedelta

import httpx
from pydantic import ValidationError

from .. import search_store
from ..planning_models import Admission, Destination, Forecast, Leg, LocalEvent, Place, Point

GEOCODER = "https://geocoding-api.open-meteo.com/v1/search"
OVERPASS = "https://overpass-api.de/api/interpreter"
FORECAST = "https://api.open-meteo.com/v1/forecast"

# Same supported IATA destinations as the travel form, with disambiguation where needed.
AIRPORT_CITIES = {
    "KTW": ("Katowice", "PL"), "KRK": ("Kraków", "PL"), "WAW": ("Warszawa", "PL"), "GDN": ("Gdańsk", "PL"),
    "WRO": ("Wrocław", "PL"), "POZ": ("Poznań", "PL"), "BCN": ("Barcelona", "ES"), "LIS": ("Lizbona", "PT"),
    "OPO": ("Porto", "PT"), "FCO": ("Rzym", "IT"), "CIA": ("Rzym", "IT"), "MXP": ("Mediolan", "IT"), "CDG": ("Paryż", "FR"),
    "LHR": ("Londyn", "GB"), "MAD": ("Madryt", "ES"), "PMO": ("Palermo", "IT"), "BRI": ("Bari", "IT"),
}


class LocalDataError(ValueError):
    pass


async def fetch(client: httpx.AsyncClient, url: str, params: dict, ttl: int, *, post: bool = False, rate_key: str | None = None) -> dict:
    key = "destination:" + hashlib.sha256(json.dumps([url, params, post], sort_keys=True).encode()).hexdigest()
    cached = await search_store.get(key)
    if cached is not None:
        return cached
    if rate_key:
        for _ in range(12):
            if await search_store.reserve(rate_key, 1100):
                break
            await asyncio.sleep(.2)
        else:
            raise LocalDataError("Routing jest chwilowo zajęty.")
        cached = await search_store.get(key)
        if cached is not None:
            return cached
    try:
        response = await (client.post(url, data=params) if post else client.get(url, params=params))
        response.raise_for_status()
        raw = response.json()
        if not isinstance(raw, dict) or raw.get("error") or raw.get("remark"):
            raise ValueError("Provider response")
    except (httpx.HTTPError, ValueError) as exc:
        raise LocalDataError("Dostawca danych jest niedostępny.") from exc
    await search_store.put(key, raw, ttl)
    return raw


async def destination(client: httpx.AsyncClient, text: str) -> Destination | None:
    text = text.strip()
    code = re.search(r"(?:^|\()([A-Z]{3})(?:$|\))", text)
    if code and code[1] in AIRPORT_CITIES:
        name, country = AIRPORT_CITIES[code[1]]
    elif re.fullmatch(r"[A-Za-z]{3}", text) and text.isupper():
        return None
    else:
        name, _, region = text.partition(",")
        name = re.sub(r"\s*\([A-Z]{3}\)\s*$", "", name).strip()
        country = region.strip().upper() if len(region.strip()) == 2 else ""
    if len(name) < 2:
        return None
    # Polskie nazwy (Rzym, Wiedeń, Mediolan) geokoder rozpoznaje tylko z language=pl;
    # z "en" zwracał np. wieś Rzym na Podkarpaciu albo dzielnicę "Warszawa" w Ohio.
    params = {"name": name, "language": "pl", "count": 10}
    if country:
        params["countryCode"] = country
    raw = await fetch(client, GEOCODER, params, 86400)
    for result in best_matches(name, raw.get("results") or []):
        try:
            return Destination(name=result["name"], country=result.get("country") or "",
                               lat=result["latitude"], lon=result["longitude"])
        except (KeyError, TypeError, ValidationError):
            continue
    return None


def plain(text: str) -> str:
    """Nazwa bez wielkich liter i znaków diakrytycznych: "Kraków" == "krakow"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("ł", "l"))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).strip()


def best_matches(query: str, results: list) -> list[dict]:
    """Najpierw miejscowości o tej samej nazwie, potem największe (stolice przed wsiami o tej nazwie)."""
    wanted = plain(query)

    def rank(item):
        index, result = item
        name = plain(str(result.get("name") or ""))
        populated = str(result.get("feature_code") or "").startswith("PPL")
        population = result.get("population") if isinstance(result.get("population"), (int, float)) else 0
        return (name != wanted, not populated, -population, index)

    return [result for _, result in sorted(enumerate(r for r in results if isinstance(r, dict)), key=rank)]


async def places(client: httpx.AsyncClient, center: Destination) -> list[Place]:
    around = f"(around:6000,{center.lat},{center.lon})"
    query = (
        '[out:json][timeout:10];('
        f'nwr{around}["tourism"~"^(museum|gallery|attraction|viewpoint|zoo|aquarium)$"]["name"];'
        f'nwr{around}["leisure"="park"]["name"];'
        f'nwr{around}["historic"~"^(castle|monument|archaeological_site|ruins)$"]["name"];'
        ');out center 100;'
        f'nwr{around}["amenity"~"^(restaurant|cafe)$"]["name"];out center 100;'
    )
    raw = await fetch(client, os.getenv("OVERPASS_URL", OVERPASS), {"data": query}, 3600, post=True)
    results = []
    for row in raw.get("elements") or []:
        try:
            tags = row["tags"]
            category = tags.get("amenity") or tags.get("tourism") or tags.get("leisure") or tags.get("historic")
            food = category in {"restaurant", "cafe"}
            coords = row.get("center", row)
            fee = tags.get("charge") or ("Wstęp bezpłatny wg OSM" if tags.get("fee") == "no" else None)
            results.append(Place(
                admission=Admission(terms=str(fee)[:240], url=f'https://www.openstreetmap.org/{row["type"]}/{row["id"]}', checked=date.today()) if fee and not food else None,
                id=f'{row["type"]}/{row["id"]}', lat=coords["lat"], lon=coords["lon"],
                name=tags["name"], category=category, kind="food" if food else "attraction",
                indoor=food or category in {"museum", "gallery", "aquarium"} or tags.get("indoor") == "yes",
                website=next((site for site in (tags.get("website"), tags.get("contact:website")) if isinstance(site, str) and site.startswith(("https://", "http://"))), None),
                cuisine=tags.get("cuisine"), opening_hours=tags.get("opening_hours"),
                free={"yes": False, "no": True}.get(tags.get("fee")),
            ))
        except (KeyError, TypeError, ValidationError):
            continue
    # Deduplicate OSM nodes and ways describing the same venue without merging different branches.
    unique = {(place.name.casefold(), round(place.lat, 3), round(place.lon, 3)): place for place in results}
    return list(unique.values())


async def events(client: httpx.AsyncClient, center: Destination, start: date, end: date) -> list[LocalEvent]:
    endpoint = "https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/evenements-publics-openagenda/records"
    params = {
        "select": "title_fr,location_name,canonicalurl,status,timings,attendancemode,conditions_fr",
        "where": (f"within_distance(location_coordinates, geom'POINT({center.lon} {center.lat})', 15km) "
                  f"and firstdate_begin < date'{end + timedelta(days=2)}' "
                  f"and lastdate_end >= date'{start - timedelta(days=1)}'"),
        "order_by": "firstdate_begin desc", "limit": 100,
    }
    raw = await fetch(client, endpoint, params, 900)
    found = {}
    for row in raw.get("results", []):
        try:
            if not isinstance(row, dict):
                continue
            def decoded(key, default):
                value = row.get(key) or default
                return json.loads(value) if isinstance(value, str) else value
            if decoded("status", {}).get("id") != 1:
                continue
            if decoded("attendancemode", {}).get("label", {}).get("en") == "Online":
                continue
            url = row["canonicalurl"]
            if not url.startswith("https://openagenda.com/"):
                continue
            terms = unescape(re.sub(r"<[^>]+>", " ", row.get("conditions_fr") or "")).strip()
            admission = Admission(terms=terms[:400], url=url, checked=date.today()) if terms else None
            for slot in decoded("timings", []):
                if not isinstance(slot, dict) or not isinstance(slot.get("begin"), str):
                    continue
                try:
                    begin = datetime.fromisoformat(slot["begin"])
                except ValueError:
                    continue
                if "T" not in slot["begin"] and " " not in slot["begin"]:
                    stamp = begin.date().isoformat()
                else:
                    stamp = begin.isoformat()
                if start <= begin.date() <= end and row.get("title_fr"):
                    found[url, begin] = LocalEvent(admission=admission, title=row["title_fr"], venue=row.get("location_name") or "",
                                                   starts_at=stamp, url=url)
        except (TypeError, KeyError, ValueError, AttributeError):
            continue
    return sorted(found.values(), key=lambda event: event.starts_at)[:30]


async def weather(client: httpx.AsyncClient, center: Destination, start: date, end: date) -> list[Forecast]:
    today = date.today()
    if end < today or start > today + timedelta(days=15):
        return []
    raw = await fetch(client, FORECAST, {
        "latitude": center.lat, "longitude": center.lon, "timezone": "auto", "forecast_days": 16,
        "daily": "temperature_2m_max,precipitation_probability_max,weather_code",
    }, 1800)
    daily = raw.get("daily") or {}
    forecasts = []
    for day, temp, rain, code in zip(*(daily.get(key) or [] for key in
        ("time", "temperature_2m_max", "precipitation_probability_max", "weather_code"))):
        try:
            item = Forecast(date=day, max_temp=temp, precipitation=rain, code=code)
            if start <= item.date <= end:
                forecasts.append(item)
        except ValidationError:
            continue
    return forecasts


async def driving_route(client: httpx.AsyncClient, start: Point, end: Point) -> dict | None:
    """Pełna trasa samochodowa z odcinkami (numery dróg, geometria) do analizy winiet."""
    base = os.getenv("OSRM_DRIVING_URL") or "https://routing.openstreetmap.de/routed-car"
    raw = await fetch(client, f"{base.rstrip('/')}/route/v1/driving/{start.lon},{start.lat};{end.lon},{end.lat}",
                      {"overview": "false", "steps": "true", "geometries": "geojson"}, 86400, rate_key="osrm")
    if raw.get("code") != "Ok" or not raw.get("routes"):
        return None
    return raw["routes"][0]


async def route(client: httpx.AsyncClient, start: Place, end: Place, mode: str) -> Leg | None:
    foot = mode == "walking"
    default = "https://routing.openstreetmap.de/routed-foot" if foot else "https://routing.openstreetmap.de/routed-car"
    base = os.getenv("OSRM_FOOT_URL" if foot else "OSRM_DRIVING_URL") or default
    coords = f"{start.lon},{start.lat};{end.lon},{end.lat}"
    profile = "foot" if foot else "driving"
    raw = await fetch(client, f"{base.rstrip('/')}/route/v1/{profile}/{coords}",
                      {"overview": "false", "steps": "false"}, 3600, rate_key="osrm")
    if raw.get("code") != "Ok" or not raw.get("routes"):
        return None
    result = raw["routes"][0]
    return Leg(distance_m=result["distance"], duration_seconds=result["duration"], mode=mode)

