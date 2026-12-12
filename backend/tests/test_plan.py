"""Testujemy przepływ bez prawdziwego API LLM — dzięki temu nie zużywa kredytów."""
import json
from fastapi.testclient import TestClient
import app.graph as workflow
from app.main import app
from app.schemas import TravelRequirements, find_missing


async def fake_generate_text(instructions: str, message: str) -> str:
    if "Coordinator Agent" in instructions:
        return json.dumps({
            "origin": None,
            "destination": "Barcelona",
            "departure_date": None,
            "return_date": None,
            "month": 5,
            "duration_days": 4,
            "travelers": 2,
            "budget_amount": 5000,
            "currency": "PLN",
            "interests": ["architecture", "beaches"],
            "constraints": [],
        })
    return "## Dzień 1\nWstępny plan bez danych live."


def test_missing_fields():
    req = TravelRequirements(destination="Barcelona", travelers=2)
    assert find_missing(req) == ["origin", "departure_date", "return_date", "budget_amount", "currency"]


def test_coordinator_then_complete(monkeypatch):
    monkeypatch.setattr(workflow, "generate_text", fake_generate_text)
    client = TestClient(app)
    first = client.post("/api/plan", json={"prompt": "4 dni w Barcelonie w maju, 2 osoby"})
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "needs_input"
    assert first.json()["plan"] is None
    assert first.json()["missing_fields"] == ["origin", "departure_date", "return_date"]

    req = first.json()["requirements"]
    req.update(origin="Katowice", departure_date="2027-05-04", return_date="2027-05-08")
    final = client.post("/api/plan/complete", json=req)
    assert final.status_code == 200, final.text
    assert final.json()["status"] == "ready"
    assert "Dzień 1" in final.json()["plan"]


def test_reversed_dates_rejected():
    client = TestClient(app)
    req = dict(
        origin="Katowice", destination="Barcelona", departure_date="2027-05-08",
        return_date="2027-05-04", travelers=2, budget_amount=5000, currency="PLN"
    )
    response = client.post("/api/plan/complete", json=req)
    assert response.status_code == 422
