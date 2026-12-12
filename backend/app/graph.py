"""TravelCrew AI v2: Coordinator -> walidacja -> (uzupełnienie danych | Planner).

Coordinator zwraca dane, a nie opis tekstowy. Planner powstaje dopiero,
gdy są dane niezbędne do wykonania wyszukiwań w kolejnych etapach.
"""
import json
import re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from .llm import generate_text
from .schemas import TravelRequirements, find_missing


class TripState(TypedDict, total=False):
    offers: list[dict]
    prompt: str
    requirements: dict[str, Any]
    missing_fields: list[str]
    plan: str | None


COORDINATOR_INSTRUCTIONS = """Jesteś Coordinator Agent systemu TravelCrew AI.
Zamień wypowiedź użytkownika na JEDEN poprawny obiekt JSON. Nie używaj Markdown,
bloków ``` ani komentarzy. Zwróć wyłącznie JSON.

Dozwolone klucze JSON:
origin, destination, departure_date, return_date, month, preferred_month, duration_days,
travelers, budget_amount, currency, interests, constraints.

Zasady:
- NIE wymyślaj lotniska wylotu ani miasta początkowego.
- NIE wymyślaj dat dziennych ani roku. Jeśli użytkownik mówi jedynie „w maju”,
  ustaw month=5, ale departure_date=null, return_date=null.
- Gdy podano miesiąc i rok, zapisz preferred_month w formacie RRRR-MM, bez zgadywania roku.
- Daty w pełnym formacie RRRR-MM-DD, kiedy rok, miesiąc i dzień są podane.
- Jeśli miesiąc albo czas trwania nie są podane, ustaw odpowiednio null.
- Budżet jako liczba, np. 5000. „zł” oznacza currency="PLN", „EUR” oznacza "EUR".
- Nie przeliczaj walut, nie szacuj cen, niczego nie dopowiadaj.
- interests i constraints muszą być tablicami napisów, nawet gdy są puste.
- Brakujące wartości ustaw na null.

Przykładowa struktura (nie kopiuj wartości):
{"origin":null,"destination":null,"departure_date":null,"return_date":null,
 "month":null,"preferred_month":null,"duration_days":null,"travelers":null,"budget_amount":null,
 "currency":null,"interests":[],"constraints":[]}
"""


class CoordinatorFormatError(ValueError):
    pass


def parse_requirements(raw: str) -> TravelRequirements:
    """Parsuje JSON z tekstu LLM. Nie zgaduje brakujących wartości."""
    text = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    try:
        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise CoordinatorFormatError("Coordinator nie zwrócił obiektu JSON")
        return TravelRequirements.model_validate(payload)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise CoordinatorFormatError("Niepoprawna struktura danych od Coordinator Agent") from exc


async def coordinator(state: TripState) -> dict:
    raw = await generate_text(COORDINATOR_INSTRUCTIONS, state["prompt"])
    requirements = parse_requirements(raw)
    return {
        "requirements": requirements.model_dump(mode="json"),
        "missing_fields": find_missing(requirements),
        "plan": None,
    }


async def planner(state: TripState) -> dict:
    requirements = TravelRequirements.model_validate(state["requirements"])
    missing = find_missing(requirements)
    if missing:
        raise ValueError(f"Nie można planować, brakuje pól: {', '.join(missing)}")

    result = await generate_text(
        "Jesteś Planner Agent systemu TravelCrew AI. Zwróć po polsku zwięzły, "
        "czytelny wstępny harmonogram w Markdown, dzień po dniu. "
        "Uwzględnij zainteresowania, daty oraz budżet z JSON. "
        "Jeśli podano wybrane oferty, użyj ich jako danych wejściowych i zachowaj podane kwoty. "
        "Nie wymyślaj cen, konkretnych lotów, potwierdzonej dostępności czy rezerwacji. "
        "Wymień dane, które wymagają późniejszej weryfikacji. "
        "Nie podawaj hipotetycznych cen jako sprawdzonych ofert.",
        json.dumps({"requirements": requirements.model_dump(mode="json"), "offers": state.get("offers", [])}, ensure_ascii=False, indent=2),
    )
    return {"plan": result}


def route_after_coordinator(state: TripState) -> Literal["needs_input", "planner"]:
    return "needs_input" if state["missing_fields"] else "planner"

builder = StateGraph(TripState)
builder.add_node("coordinator", coordinator)
builder.add_node("planner", planner)
builder.add_edge(START, "coordinator")
builder.add_conditional_edges(
    "coordinator",
    route_after_coordinator,
    {"needs_input": END, "planner": "planner"},
)
builder.add_edge("planner", END)
graph = builder.compile()

# Po uzupełnieniu pól przez użytkownika nie wywołujemy Coordinatora drugi raz.
planner_builder = StateGraph(TripState)
planner_builder.add_node("planner", planner)
planner_builder.add_edge(START, "planner")
planner_builder.add_edge("planner", END)
planner_graph = planner_builder.compile()
