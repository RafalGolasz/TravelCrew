from datetime import date, timedelta

from app.planning import optimize
from app.planning_models import OfferSummary
from app.schemas import TravelRequirements


def requirements():
    start = date.today() + timedelta(days=5)
    return TravelRequirements(origin="AAA", destination="BBB", departure_date=start, return_date=start+timedelta(days=2),
                              travelers=2, budget_amount=1000, currency="PLN")


def quote(id_, kind, price, **kwargs):
    return OfferSummary(id=id_, kind=kind, price=price, seller=id_, currency="PLN", fetched_at="2026-11-29", **kwargs)


def test_optimizer_tradeoffs_and_incomplete_pool():
    req = requirements()
    pool = [quote("slow","flight",100,stops=2,duration_minutes=720),
            quote("fast","flight",220,stops=0,duration_minutes=120),
            quote("simple","hotel",100,rating=3), quote("luxury","hotel",400,rating=5)]
    result = optimize({"requirements":req,"offers":pool})
    assert [[o.id for o in v.offers] for v in result["variants"]] == [
        ["slow","simple"], ["fast","simple"], ["fast","luxury"]]
    assert optimize({"requirements":req,"offers":[]})["notices"]
    req.budget_amount = 50
    for variant in optimize({"requirements":req,"offers":pool})["variants"]:
        assert variant.budget.remaining < 0


def test_workflow_limit_parallel_and_cache(monkeypatch):
    import asyncio
    import httpx
    from app import search_store
    from app.providers import serpapi
    calls = []
    client = httpx.AsyncClient

    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"search_metadata": {"status": "Success"}})

    monkeypatch.setenv("SERPAPI_API_KEY", "fixture")
    monkeypatch.setenv("SERPAPI_WORKFLOW_MAX", "2")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(search_store, "_local", {})
    monkeypatch.setattr(search_store, "_workflows", {})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond)))

    async def run():
        meter = serpapi.Usage("workflow-test")
        token = serpapi.usage.set(meter)
        try:
            results = await asyncio.gather(*(serpapi.search_serpapi({"q": value}) for value in ["a","a","b","c"]),
                                           return_exceptions=True)
            assert len(calls) == meter.calls == 2 and meter.cached == 1 and meter.limited
            assert sum(isinstance(value, serpapi.SerpApiError) for value in results) == 1
        finally:
            serpapi.usage.reset(token)
    asyncio.run(run())


def test_hotel_refresh_changes_price_only_on_identity_match(monkeypatch):
    import asyncio
    from app import offers, search_store
    monkeypatch.delenv("REDIS_URL", raising=False)
    req = requirements()
    target = {"kind":"hotel", "params":{"adults":2,"currency":"PLN","property_token":"prop",
              "check_in_date":str(req.departure_date),"check_out_date":str(req.return_date)}}
    row = {"source":"shop", "rate_id":"double-flex", "meal_plan":"breakfast", "total_rate":{"extracted_lowest":200}}
    async def provider(_):
        return {"prices":[row]}
    monkeypatch.setattr(offers,"provider",provider)
    original = asyncio.run(offers.list_quotes(target)).offers[0]
    entry = {"quote":original.model_dump(mode="json"),"target":target}
    row["total_rate"]["extracted_lowest"] = 250
    assert asyncio.run(offers.refresh_quote(entry))["quote"]["price"] == 250
    row["meal_plan"] = "none"
    assert asyncio.run(offers.refresh_quote(entry))["quote"]["status"] == "unconfirmed"
    assert entry["quote"]["price"] == 200


def test_hours_and_fixed_events():
    from app.schedule import allows_visit, timed_event
    from app.planning_models import LocalEvent
    day = date.today() + timedelta(days=(7-date.today().weekday())%7 + 7)
    hours = "Mo-Fr 09:00-17:00; Tu off"
    assert allows_visit(hours, day, "15:30", 90)
    assert not allows_visit(hours, day, "16:00", 90)
    assert not allows_visit(hours, day+timedelta(days=1), "10:00", 60)
    assert allows_visit(None, day, "10:00", 90) is None
    def event(stamp):
        return LocalEvent(title="Koncert", venue="Sala", url="https://example.com", starts_at=stamp)
    fixed = event(str(day)+"T19:30:00+01:00")
    assert timed_event([event(str(day)),event(str(day-timedelta(days=1))+"T19:30"),fixed],day) == (fixed,1170)


def test_budget_exact_group_totals_and_unknowns():
    from decimal import Decimal
    from app.planning import budget_for
    req = requirements()
    req.estimates_per_person = {"food": Decimal("15.32")}
    budget = budget_for([quote("f","flight",199.99),quote("h","hotel",None)], req)
    assert budget.known_total == 199.99 and budget.estimated_total == 30.64 and budget.projected_total == 230.63
    assert len(budget.categories) == 6 and "nocleg" in budget.missing


def test_migration_registry_is_transactional_and_repeatable(tmp_path):
    import os
    import psycopg
    import pytest
    from uuid import uuid4
    from app.migrate import apply
    url = os.getenv("TRAVELCREW_TEST_DATABASE")
    if not url:
        pytest.skip("Wymaga oddzielnej bazy testowej")
    (tmp_path/"init.sql").write_text("CREATE TABLE probe(n int)",encoding="utf8")
    (tmp_path/"001_first.sql").write_text("INSERT INTO probe VALUES (1)",encoding="utf8")
    (tmp_path/"002_second.sql").write_text("UPDATE probe SET n=n+1",encoding="utf8")
    with psycopg.connect(url) as conn:
        schema = "test_" + uuid4().hex
        conn.execute("CREATE SCHEMA " + schema)
        conn.execute("SET LOCAL search_path TO " + schema)
        apply(conn,tmp_path)
        apply(conn,tmp_path)
        assert conn.execute("SELECT n FROM probe").fetchall() == [(2,)]
        assert conn.execute("SELECT count(*) FROM travelcrew_migrations").fetchone() == (3,)
        conn.rollback()


def test_calendar_keeps_first_term_when_next_call_hits_limit(monkeypatch):
    import asyncio
    from app import flights
    from app.flight_schemas import CalendarRequest
    from app.providers.serpapi import SerpApiError
    start = (date.today().replace(day=1) + timedelta(days=62)).replace(day=1)
    calls = []
    async def search(params):
        calls.append(params)
        if len(calls) > 1:
            raise SerpApiError("Limit testowy",429)
        return {"prices":[]}
    monkeypatch.setattr(flights,"search_serpapi",search)
    monkeypatch.delenv("REDIS_URL", raising=False)
    result = asyncio.run(flights.search_calendar(CalendarRequest(origin_iata="KTW",destination_iata="BCN",
                         month=start.strftime("%Y-%m"),min_nights=3,max_nights=5)))
    assert len(calls) == 2 and result.request_count == 1 and "Limit testowy" in result.warning


def test_long_verified_transfer_and_event_do_not_overlap(monkeypatch):
    import asyncio
    from app.planning import build_days, transport
    from app.planning_models import Destination, Leg, LocalEvent, Place
    from app.providers import local_data
    req = requirements()
    day = req.departure_date + timedelta(days=1)
    place = lambda i,kind: Place(id=str(i),name=str(i),category="museum" if kind=="attraction" else "restaurant",
                                 kind=kind,lat=42,lon=12+i*.001,opening_hours="24/7")
    state = {"requirements":req,"destination":Destination(name="City",lat=42,lon=12),
             "forecasts":[],"notices":[],"attractions":[place(1,"attraction"),place(2,"attraction")],
             "food":[place(3,"food")],"events":[LocalEvent(title="Concert",venue="Hall",url="https://example.com",
                                                         starts_at=str(day)+"T16:00")], **optimize({"requirements":req,"offers":[]})}
    state.update(build_days(state))
    async def route(*args):
        return Leg(distance_m=9000,duration_seconds=7200,mode="walking")
    monkeypatch.setattr(local_data,"route",route)
    updated = asyncio.run(transport(state))
    for var in updated["variants"]:
        planned = var.days[1]
        assert planned.event.title == "Concert"
        assert len(planned.stops) == 1 and planned.stops[0].hours_verified
