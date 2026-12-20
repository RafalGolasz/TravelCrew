"""Winiety i płatne odcinki na trasie samochodowej, bez sieci."""
import asyncio
from datetime import date

import httpx
import pytest

from app import tolls


def step(ref, km, *coords):
    return {"ref": ref, "distance": km * 1000, "geometry": {"coordinates": [list(c) for c in coords]}}


def route(*steps):
    return {"legs": [{"steps": list(steps)}]}


@pytest.mark.parametrize("lon,lat,iso", [
    (19.02, 50.26, "PL"), (16.37, 48.21, "AT"), (14.42, 50.09, "CZ"), (17.11, 48.15, "SK"),
    (19.04, 47.50, "HU"), (14.51, 46.06, "SI"), (12.50, 41.90, "IT"), (13.40, 52.52, "DE"),
])
def test_country_lookup_from_bundled_borders(lon, lat, iso):
    assert tolls.country_at(lon, lat) == iso


def test_cheapest_cover_prefers_one_long_or_two_short_vignettes():
    austria = tolls.VIGNETTES["AT"].options
    assert tolls.cheapest_cover(austria, 4) == (12.80, "10-dniowa")
    assert tolls.cheapest_cover(austria, 20)[0] == pytest.approx(19.20)  # 2 × 1-dniowa taniej niż 2-miesięczna
    assert tolls.cheapest_cover(tolls.VIGNETTES["SI"].options, 3) == (16.00, "7-dniowa")


def test_long_osrm_step_is_split_across_borders():
    # Jeden odcinek "D1" od Ostrawy do Brna i dalej do Wiednia: kraj liczony wzdłuż geometrii.
    usage_route = route(step("D1", 300, (18.29, 49.83), (16.61, 49.19), (16.37, 48.21)))
    order, usage, _ = tolls.route_usage(usage_route)
    assert order == ["CZ", "AT"]
    assert usage["CZ"]["D1"] > usage["AT"]["D1"] > 0


def report(route_, monkeypatch, *, departure=date(2027, 1, 15), returning=date(2027, 1, 18), cars=1, currency="PLN"):
    async def rates(client):
        return {"PLN": 1.0, "EUR": 4.4, "CZK": 0.18}

    monkeypatch.setattr(tolls, "exchange_rates", rates)

    async def run():
        async with httpx.AsyncClient() as client:
            return await tolls.toll_report(client, route_, departure, returning, cars, currency)

    return asyncio.run(run())


def test_vignettes_for_motorways_and_none_for_local_roads(monkeypatch):
    result = report(route(
        step("A1", 40, (18.70, 50.20), (18.40, 49.95)),              # PL, bezpłatny odcinek A1
        step("D1", 180, (18.29, 49.83), (16.80, 49.20)),             # CZ autostrada
        step("52", 40, (16.60, 49.10), (16.65, 48.80)),              # CZ droga krajowa: bez winiety
        step("A5", 20, (16.64, 48.75), (16.55, 48.45)),              # AT autostrada
    ), monkeypatch, cars=2)
    labels = [line.label for line in result.lines]
    assert labels == ["Winieta: Czechy (10-dniowa, 2 auta)", "Winieta: Austria (10-dniowa, 2 auta)"]
    assert [line.amount for line in result.lines] == [108.0, pytest.approx(112.64)]
    assert result.total == pytest.approx(220.64) and result.warnings == []


def test_unconfirmed_price_and_distance_tolls_are_flagged_not_priced(monkeypatch):
    result = report(route(
        step("A4", 60, (19.20, 50.15), (19.75, 50.05)),              # płatna A4 Katowice–Kraków
        step("M1", 50, (17.60, 47.80), (18.80, 47.55)),              # HU: cena niepotwierdzona
        step("A22", 30, (11.30, 46.30), (11.20, 45.60)),             # IT: opłaty na bramkach
    ), monkeypatch)
    hungary = next(line for line in result.lines if "Węgry" in line.label)
    assert hungary.amount is None and hungary.url
    assert result.total == 0
    assert any("A4 Katowice–Kraków" in warning for warning in result.warnings)
    assert any("Włoszech" in warning for warning in result.warnings)


def test_missing_exchange_rate_keeps_original_price(monkeypatch):
    async def no_rates(client):
        return None

    monkeypatch.setattr(tolls, "exchange_rates", no_rates)

    async def run():
        async with httpx.AsyncClient() as client:
            return await tolls.toll_report(client, route(step("D1", 100, (18.29, 49.83), (16.80, 49.20))),
                                           date(2027, 1, 15), date(2027, 1, 18), 1, "PLN")

    result = asyncio.run(run())
    assert result.lines[0].amount is None and result.lines[0].original == "300 CZK" and result.total == 0
