"""Build and validate comparisons from offers previously retrieved from SerpApi."""
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field

from . import search_store
from .providers.serpapi import usage
from .planning import compare
from .planning_models import Comparison, OfferSummary
from .schemas import TravelRequirements, find_missing
from .trips import resolve_offers

router = APIRouter(prefix="/api/plan", tags=["Warianty podróży"])


class CompareRequest(TravelRequirements):
    offer_ids: list[str] = Field(default_factory=list, max_length=18)
    mode: Literal["walking", "driving"] = "walking"


class CompareResponse(Comparison):
    id: str
    provider_requests: int = 0
    cache_hits: int = 0


@router.post("/variants", response_model=CompareResponse)
async def compare_trip(request: CompareRequest):
    requirements = TravelRequirements.model_validate(request.model_dump())
    if find_missing(requirements):
        raise HTTPException(422, "Uzupełnij daty, trasę, skład grupy, budżet i walutę.")
    offers = await resolve_offers(request, allow_alternatives=True)
    comparison = await compare(requirements, [OfferSummary.model_validate(entry["quote"]) for entry in offers], request.mode)
    ref = uuid4().hex
    await search_store.put(f"comparison:{ref}", {
        "requirements": requirements.model_dump(mode="json"),
        "comparison": comparison.model_dump(mode="json"), "choices": offers,
    }, 1800)
    meter = usage.get()
    return CompareResponse(id=ref, provider_requests=meter.calls if meter else 0,
                           cache_hits=meter.cached if meter else 0, **comparison.model_dump())

