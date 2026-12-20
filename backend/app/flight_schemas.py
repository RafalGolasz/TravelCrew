"""Modele API: kalendarz SerpApi, szczegóły lotów, porównanie hoteli."""
from __future__ import annotations

import calendar
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


Currency = Literal["PLN", "EUR", "USD"]


class CalendarRequest(BaseModel):
    origin_iata: str = Field(pattern=r"^[A-Z]{3}$", description="Kod lotniska IATA, np. KTW")
    destination_iata: str = Field(pattern=r"^[A-Z]{3}$", description="Kod lotniska IATA, np. BCN")
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    min_nights: int = Field(ge=1, le=21)
    max_nights: int = Field(ge=1, le=21)
    allow_extra_length: bool = False
    adults: int = Field(default=2, ge=1, le=8)
    currency: Currency = "PLN"

    @field_validator("origin_iata", "destination_iata", mode="before")
    @classmethod
    def upper_code(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def check(self):
        if self.origin_iata == self.destination_iata:
            raise ValueError("Lotnisko wylotu i przylotu muszą się różnić")
        if self.max_nights < self.min_nights:
            raise ValueError("Maksymalna liczba nocy nie może być mniejsza od minimalnej")
        count = self.max_nights - self.min_nights + 1
        if count > 4 or (count == 4 and not self.allow_extra_length):
            raise ValueError("Wybierz do 3 długości pobytu lub potwierdź czwarte zapytanie")
        y, m = map(int, self.month.split("-"))
        first = date(y, m, 1)
        today = date.today()
        if date(y, m, calendar.monthrange(y, m)[1]) <= today:
            raise ValueError("Wybrany miesiąc musi zawierać przyszłe daty")
        if y > today.year + 2:
            raise ValueError("Wybierz termin nie dalszy niż 2 lata od dziś")
        return self


class CalendarItem(BaseModel):
    departure_date: date
    return_date: date
    nights: int
    price: float | None = Field(default=None, gt=0)
    fetched_at: str | None = None
    low_price: bool = False


class CalendarResponse(BaseModel):
    search_id: str
    origin_iata: str
    destination_iata: str
    month: str
    adults: int
    currency: Currency
    fetched_at: str
    items: list[CalendarItem]
    request_count: int
    min_nights: int | None = None
    max_nights: int | None = None
    mode: Literal["calendar", "exact"] = "calendar"
    transport: Literal["flight", "car", "train"] = "flight"
    warning: str | None = None


class DatesRequest(BaseModel):
    search_id: str = Field(min_length=10, max_length=100)
    departure_date: date
    return_date: date


class FlightOption(BaseModel):
    airline: str
    departure_time: str | None = None
    arrival_time: str | None = None
    duration_minutes: int | None = None
    stops: int | None = None
    price: float | None = None
    departure_token: str | None = None
    offer_ref: str | None = None
    flight_numbers: list[str] = Field(default_factory=list)


class FlightDetailsResponse(BaseModel):
    direction: Literal["outbound", "return"]
    currency: Currency
    date: date
    options: list[FlightOption]
    fetched_at: str
    note: str


class ReturnRequest(DatesRequest):
    for_comparison: bool = False
    departure_token: str = Field(min_length=8, max_length=12000)


class CompareHotelsRequest(BaseModel):
    search_id: str = Field(min_length=10, max_length=100)
    city: str = Field(min_length=2, max_length=100)

    @field_validator("city")
    @classmethod
    def strip_city(cls, v: str) -> str:
        return v.strip()


class HotelCandidate(BaseModel):
    name: str
    price_total: float | None = None
    rating: float | None = None
    url: str | None = None
    offer_ref: str | None = None
    fetched_at: str | None = None


class HotelComparisonItem(BaseModel):
    departure_date: date
    return_date: date
    nights: int
    calendar_flight_price: float | None
    hotel: HotelCandidate | None = None
    alternatives: list[HotelCandidate] = Field(default_factory=list)
    indicative_total: float | None = None
    error: str | None = None


class HotelsComparisonResponse(BaseModel):
    currency: Currency
    fetched_at: str
    compared: list[HotelComparisonItem]
    note: str

class ExactDatesRequest(BaseModel):
    origin_iata: str = Field(pattern=r"^[A-Z]{3}$")
    destination_iata: str = Field(pattern=r"^[A-Z]{3}$")
    departure_date: date
    return_date: date
    adults: int = Field(default=2, ge=1, le=8)
    currency: Currency = "PLN"

    @model_validator(mode="after")
    def check(self):
        if self.origin_iata == self.destination_iata:
            raise ValueError("Lotniska muszą się różnić")
        if self.departure_date < date.today() or self.return_date <= self.departure_date:
            raise ValueError("Wybierz przyszłe daty z powrotem po wylocie")
        return self


class SearchArchive(BaseModel):
    term: CalendarItem | None = None
    outbound: FlightDetailsResponse | None = None
    returning: FlightDetailsResponse | None = None
    hotels: HotelsComparisonResponse | None = None


class ArchivedSearch(CalendarResponse):
    archive: SearchArchive | None = None
