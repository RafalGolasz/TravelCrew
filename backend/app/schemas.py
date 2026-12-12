"""Ustrukturyzowane dane podróży. Ten model będzie współdzielony z kolejnymi agentami."""
from datetime import date
from typing import Annotated, Literal
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


from .planning_models import Comparison, Style


class TravelRequirements(BaseModel):
    # LLM może zwrócić dodatkowe pola; dopóki ich nie obsługujemy, nie zapisujemy ich.
    model_config = ConfigDict(extra="ignore")

    origin: str | None = None
    destination: str | None = None
    destination_city: str | None = Field(default=None, max_length=120)
    departure_date: date | None = None
    return_date: date | None = None
    month: int | None = Field(default=None, ge=1, le=12)
    preferred_month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    duration_days: int | None = Field(default=None, ge=1, le=365)
    travelers: int | None = Field(default=None, ge=1, le=30)
    estimates_per_person: dict[Literal['food','local','tickets','other'], Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]] = Field(default_factory=dict)
    strict_budget: bool = False
    budget_amount: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    currency: str | None = None
    interests: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)

    @field_validator("origin", "destination", "currency", mode="before")
    @classmethod
    def clean_short_text(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Wartość musi być tekstem")
        return value.strip() or None

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.upper()
        if len(value) != 3 or not value.isalpha():
            raise ValueError("Waluta musi być kodem ISO, np. PLN lub EUR")
        return value

    @field_validator("interests", "constraints")
    @classmethod
    def clean_tags(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if isinstance(value, str) and value.strip()]

    @model_validator(mode="after")
    def validate_date_order(self):
        if self.preferred_month:
            year, month = map(int, self.preferred_month.split("-"))
            date(year, month, 1)
            if self.month is not None and month != self.month:
                raise ValueError("Miesiąc musi być zgodny z podanym rokiem i miesiącem")
        if self.departure_date and self.return_date and self.return_date <= self.departure_date:
            raise ValueError("Data powrotu musi być późniejsza niż data wyjazdu")
        return self


# W MVP zakładamy podróż z wyjazdem/wylotem, w konkretnych datach i z budżetem.
# Rozróżniamy brak pola od nieprawidłowego formatu: format sprawdza Pydantic.
REQUIRED_FIELDS = (
    "origin",
    "destination",
    "departure_date",
    "return_date",
    "travelers",
    "budget_amount",
    "currency",
)


def find_missing(requirements: TravelRequirements) -> list[str]:
    return [name for name in REQUIRED_FIELDS if getattr(requirements, name) is None]


class PlanRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=3000)


class PlanResponse(BaseModel):
    status: Literal["needs_input", "ready"]
    requirements: TravelRequirements
    missing_fields: list[str] = Field(default_factory=list)
    plan: str | None = None
    comparison: Comparison | None = None
    selected_variant: Style | None = None
