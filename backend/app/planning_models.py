from datetime import date
from typing import Literal

from decimal import Decimal

from pydantic import BaseModel, Field, computed_field

from .offers import Quote

Style = Literal["economic", "balanced", "comfort"]


class Point(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Destination(Point):
    name: str
    country: str = ""


class Admission(BaseModel):
    amount_per_person: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    currency: str | None = None
    pass_id: str | None = None
    terms: str
    url: str
    checked: date


class Place(Point):
    price_level: str | None = None
    website: str | None = None
    rating: float | None = None
    reviews: int | None = None
    admission: Admission | None = None
    id: str
    name: str
    category: str
    kind: Literal["attraction", "food"]
    indoor: bool = False
    cuisine: str | None = None
    opening_hours: str | None = None
    free: bool | None = None
    source: str = "OpenStreetMap"


class Forecast(BaseModel):
    date: date
    max_temp: float | None
    precipitation: int | None
    code: int | None
    source: str = "Open-Meteo"


class Leg(BaseModel):
    distance_m: float = Field(ge=0)
    duration_seconds: float = Field(ge=0)
    mode: Literal["walking", "driving"]
    source: str = "OSRM"


class Stop(BaseModel):
    time: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    place: Place
    transport: Leg | None = None
    hours_verified: bool = False
    reason: str | None = None
    visit_minutes: int = 90


class LocalEvent(BaseModel):
    admission: Admission | None = None
    title: str
    venue: str
    starts_at: str
    url: str


class Day(BaseModel):
    event: LocalEvent | None = None
    date: date
    stops: list[Stop] = Field(default_factory=list)
    weather: Forecast | None = None
    note: str | None = None


class OfferSummary(Quote):
    source: str = ""


class CostCategory(BaseModel):
    name: str
    verified: float | None = None
    estimated: float | None = None
    unknown: bool = True


class Budget(BaseModel):
    categories: list[CostCategory] = Field(default_factory=list)
    estimated_total: float = 0
    projected_total: float | None = None
    currency: str
    limit: float
    known_total: float
    remaining: float
    missing: list[str]


    @computed_field
    @property
    def projected_remaining(self) -> float | None:
        if self.projected_total is None:
            return None
        return float(Decimal(str(self.limit)) - Decimal(str(self.projected_total)))


class Variant(BaseModel):
    score: float | None = None
    criteria: dict[str, float] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)
    id: Style
    offers: list[OfferSummary]
    budget: Budget
    days: list[Day] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class Comparison(BaseModel):
    attractions: list[Place] = Field(default_factory=list)
    food: list[Place] = Field(default_factory=list)
    events: list[LocalEvent] = Field(default_factory=list)
    destination: Destination | None = None
    variants: list[Variant]
    notices: list[str] = Field(default_factory=list)
    fetched_at: str

