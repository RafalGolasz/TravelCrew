"""Winiety i płatne autostrady na trasie samochodowej.

Kraj odcinka ustalamy lokalnie (granice Natural Earth, data/europe_borders.geojson),
a rodzaj drogi z numeru drogi podanego przez OSRM (np. "D1" w Czechach, "A22" w Austrii).
Ceny winiet pochodzą z oficjalnych sklepów operatorów (data sprawdzenia przy każdej
pozycji) i trafiają do budżetu jako szacunek. Gdy oficjalnej ceny nie udało się
potwierdzić, pokazujemy, że winieta jest wymagana, ale nie wymyślamy kwoty.
Opłat liczonych od przejechanych kilometrów nie wyceniamy: tylko je sygnalizujemy.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import httpx
from pydantic import BaseModel

from . import search_store

BORDERS = Path(__file__).with_name("data") / "europe_borders.geojson"
NBP_TABLE = "https://api.nbp.pl/api/exchangerates/tables/A/?format=json"
MIN_TOLLED_KM = 3  # krótsze fragmenty przy granicy traktujemy jako szum dokładności granic


@dataclass(frozen=True)
class Vignette:
    country: str
    roads: str  # wyrażenie regularne dla numerów dróg; "*" = cała sieć dróg krajowych
    options: tuple[tuple[int, float], ...]  # (dni ważności, cena); pusta = cena niepotwierdzona
    currency: str
    url: str
    checked: str


# Samochód osobowy do 3,5 t, najkrótsze dostępne warianty. Sprawdzone 2026-12-20.
VIGNETTES: dict[str, Vignette] = {
    "AT": Vignette("Austria", r"[AS]\d+", ((1, 9.60), (10, 12.80), (60, 32.00)), "EUR",
                   "https://shop.asfinag.at/en/toll-products/digital-vignette/?type=Car", "2026-12-20"),
    "CZ": Vignette("Czechy", r"D\d+", ((1, 230), (10, 300), (30, 480)), "CZK",
                   "https://edalnice.gov.cz/en/price-list", "2026-12-20"),
    "SK": Vignette("Słowacja", r"[DR]\d+", ((1, 8.10), (10, 10.80), (30, 17.10)), "EUR",
                   "https://eznamka.sk/en/evignettes/types-and-prices", "2026-12-20"),
    "SI": Vignette("Słowenia", r"[AH]\d+", ((7, 16.00), (30, 32.00)), "EUR",
                   "https://evinjeta.dars.si/en", "2026-12-20"),
    "BG": Vignette("Bułgaria", "*", ((1, 5.30), (7, 10.00), (30, 19.90)), "EUR",
                   "https://web.bgtoll.bg/", "2026-12-20"),
    # Oficjalne sklepy nie pozwoliły odczytać cen: winieta wymagana, kwota do sprawdzenia.
    "HU": Vignette("Węgry", r"M\d+", (), "HUF", "https://ematrica.nemzetiutdij.hu/en", "2026-12-20"),
    "CH": Vignette("Szwajcaria", r"[AN]\d+", (), "CHF", "https://via.admin.ch/shop/dashboard", "2026-12-20"),
    "RO": Vignette("Rumunia", "*", (), "RON", "https://www.erovinieta.ro/", "2026-12-20"),
}

# Prywatne, płatne dla samochodów osobowych odcinki autostrad w Polsce (odcinki państwowe są
# dla nich bezpłatne). Przybliżone prostokąty: (numer drogi, lon min, lon max, lat min, lat max, opis).
PL_TOLL_SECTIONS = (
    ("A4", 19.15, 19.80, 49.95, 50.25, "A4 Katowice–Kraków"),
    ("A1", 18.40, 18.90, 53.00, 54.32, "A1 Gdańsk (Rusocin)–Toruń"),
    ("A2", 14.55, 18.15, 52.00, 52.50, "A2 Świecko–Konin"),
)

# Opłaty zależne od przejechanego odcinka: sygnalizujemy, bez wyceny.
DISTANCE_TOLLS: dict[str, tuple[str, str, str]] = {
    "IT": ("Włochy", r"A\d+", "Większość autostrad we Włoszech jest płatna na bramkach."),
    "FR": ("Francja", r"A\d+", "Większość autostrad we Francji jest płatna na bramkach."),
    "ES": ("Hiszpania", r"AP-?\d+", "Autostrady oznaczone AP są płatne."),
    "PT": ("Portugalia", r"A\d+", "Wiele autostrad w Portugalii jest płatnych, część wyłącznie elektronicznie."),
    "HR": ("Chorwacja", r"A\d+", "Autostrady w Chorwacji są płatne."),
    "RS": ("Serbia", r"A\d+", "Autostrady w Serbii są płatne na bramkach."),
    "GR": ("Grecja", r"A\d+", "Autostrady w Grecji są płatne na bramkach."),
    "MK": ("Macedonia Północna", r"A\d+", "Autostrady w Macedonii Północnej są płatne."),
}


class CostLine(BaseModel):
    label: str
    amount: float | None = None  # w walucie podróży; None = kwota nieznana
    original: str | None = None  # np. "300 CZK" przed przeliczeniem
    url: str | None = None
    note: str | None = None


class TollReport(BaseModel):
    lines: list[CostLine] = []
    warnings: list[str] = []
    countries: list[str] = []
    total: float = 0  # suma znanych kwot w walucie podróży


# --- położenie odcinka -------------------------------------------------------

@lru_cache(maxsize=1)
def _borders() -> list[tuple[str, tuple[float, float, float, float], list]]:
    data = json.loads(BORDERS.read_text(encoding="utf-8"))
    countries = []
    for feature in data["features"]:
        polygons = feature["geometry"]["coordinates"]
        xs = [x for polygon in polygons for x, _ in polygon[0]]
        ys = [y for polygon in polygons for _, y in polygon[0]]
        countries.append((feature["properties"]["iso"], (min(xs), min(ys), max(xs), max(ys)), polygons))
    return countries


def _in_ring(lon: float, lat: float, ring: list) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def country_at(lon: float, lat: float) -> str | None:
    for iso, (west, south, east, north), polygons in _borders():
        if not (west <= lon <= east and south <= lat <= north):
            continue
        for outer, *holes in polygons:
            if _in_ring(lon, lat, outer) and not any(_in_ring(lon, lat, hole) for hole in holes):
                return iso
    return None


def road_refs(ref) -> list[str]:
    """"E 75; D 1" -> ["E75", "D1"]."""
    return [part.replace(" ", "").upper() for part in str(ref or "").split(";") if part.strip()]


SAMPLE_KM = 2.0


def _km(a, b) -> float:
    """Odległość po kuli ziemskiej między punktami [lon, lat]."""
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin(math.radians(b[0] - a[0]) / 2) ** 2)
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def route_usage(route: dict) -> tuple[list[str], dict[str, dict[str, float]], list[tuple[str, float, float, float]]]:
    """Kraje w kolejności przejazdu, kilometry według kraju i numeru drogi oraz odcinki w Polsce.

    Jeden odcinek OSRM potrafi mieć setki kilometrów (np. cała A1), więc kraj sprawdzamy
    co ok. 2 km wzdłuż geometrii, a nie raz na odcinek.
    """
    order: list[str] = []
    usage: dict[str, dict[str, float]] = {}
    poland: list[tuple[str, float, float, float]] = []

    def add(point, km, refs):
        country = country_at(float(point[0]), float(point[1]))
        if country is None or km <= 0:
            return
        if country not in order:
            order.append(country)
        roads = usage.setdefault(country, {})
        for ref in refs:
            roads[ref] = roads.get(ref, 0) + km
            if country == "PL":
                poland.append((ref, float(point[0]), float(point[1]), km))

    for leg in route.get("legs") or []:
        for step in leg.get("steps") or []:
            refs = road_refs(step.get("ref")) or ["*"]
            coords = (step.get("geometry") or {}).get("coordinates") or []
            if len(coords) < 2:
                location = (step.get("maneuver") or {}).get("location")
                if location:
                    add(location, float(step.get("distance") or 0) / 1000, refs)
                continue
            measured = sum(_km(a, b) for a, b in zip(coords, coords[1:]))
            # Długość odcinka według OSRM, rozłożona proporcjonalnie na próbki geometrii.
            scale = (float(step.get("distance") or 0) / 1000) / measured if measured else 0
            chunk = 0.0
            for a, b in zip(coords, coords[1:]):
                chunk += _km(a, b)
                if chunk >= SAMPLE_KM:
                    add(b, chunk * scale, refs)
                    chunk = 0.0
            if chunk:
                add(coords[-1], chunk * scale, refs)
    return order, usage, poland


def polish_toll_sections(segments: list[tuple[str, float, float, float]]) -> list[str]:
    found = []
    for ref, west, east, south, north, label in PL_TOLL_SECTIONS:
        km = sum(length for road, lon, lat, length in segments
                 if road == ref and west <= lon <= east and south <= lat <= north)
        if km >= MIN_TOLLED_KM:
            found.append(label)
    return found


def tolled_km(roads: dict[str, float], pattern: str) -> float:
    if pattern == "*":
        return sum(roads.values())
    rule = re.compile(pattern)
    return sum(km for ref, km in roads.items() if ref != "*" and rule.fullmatch(ref))


# --- cena -------------------------------------------------------------------

def cheapest_cover(options: tuple[tuple[int, float], ...], span_days: int) -> tuple[float, str]:
    """Najtańszy sposób na przejazd tam i z powrotem: jedna winieta na cały pobyt albo dwie krótkie."""
    shortest = min(options, key=lambda option: option[1])
    candidates = [(price, f"{days}-dniowa") for days, price in options if days >= span_days]
    candidates.append((2 * shortest[1], f"2 × {shortest[0]}-dniowa (tam i z powrotem)"))
    return min(candidates)


async def exchange_rates(client: httpx.AsyncClient) -> dict[str, float] | None:
    """Kursy średnie NBP (tabela A): ile PLN za jednostkę waluty."""
    cached = await search_store.get("nbp:table-a")
    if cached is not None:
        return cached
    try:
        response = await client.get(NBP_TABLE, timeout=8)
        response.raise_for_status()
        table = response.json()[0]
        rates = {row["code"]: float(row["mid"]) for row in table["rates"]}
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return None
    rates["PLN"] = 1.0
    await search_store.put("nbp:table-a", rates, 12 * 3600)
    return rates


def convert(amount: float, source: str, target: str, rates: dict[str, float] | None) -> float | None:
    if source == target:
        return amount
    if not rates or source not in rates or target not in rates:
        return None
    return amount * rates[source] / rates[target]


async def toll_report(client: httpx.AsyncClient, route: dict, departure: date, returning: date,
                      cars: int, currency: str) -> TollReport:
    order, usage, poland = route_usage(route)
    span = (returning - departure).days + 1
    report = TollReport(countries=order)
    rates = None
    for country in order:
        roads = usage.get(country, {})
        vignette = VIGNETTES.get(country)
        if vignette and tolled_km(roads, vignette.roads) >= MIN_TOLLED_KM:
            if not vignette.options:
                report.lines.append(CostLine(label=f"Winieta: {vignette.country}", url=vignette.url,
                                             note="Wymagana na trasie. Cenę sprawdź w oficjalnym sklepie."))
                continue
            price, kind = cheapest_cover(vignette.options, span)
            original = price * cars
            rates = rates or await exchange_rates(client)
            amount = convert(original, vignette.currency, currency, rates)
            label = f"Winieta: {vignette.country} ({kind}{f', {cars} auta' if cars > 1 else ''})"
            report.lines.append(CostLine(
                label=label, amount=round(amount, 2) if amount is not None else None,
                original=f"{original:g} {vignette.currency}", url=vignette.url,
                note=(f"Cena operatora z {vignette.checked}" + ("" if amount is not None else
                      "; brak kursu walut, kwota nie została doliczona") + ".")))
            if amount is not None:
                report.total += round(amount, 2)
        if country == "PL" and (sections := polish_toll_sections(poland)):
            report.warnings.append(f"Płatny odcinek autostrady: {', '.join(sections)} (bramki lub e-TOLL, "
                                   "opłata w obie strony). Koszt nie jest doliczony do szacunku.")
        toll = DISTANCE_TOLLS.get(country)
        if toll and tolled_km(roads, toll[1]) >= MIN_TOLLED_KM:
            report.warnings.append(toll[2] + " Koszt nie jest doliczony do szacunku.")
    report.total = round(report.total, 2)
    return report
